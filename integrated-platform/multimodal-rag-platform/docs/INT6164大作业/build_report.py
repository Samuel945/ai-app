# -*- coding: utf-8 -*-
"""生成 INT6164 大作业小组报告 Word 文档：「知枢 KnowHub」。"""
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT = Path(r"E:\projects\multimodal-rag-platform\docs\INT6164大作业\小组报告_知枢KnowHub.docx")

CN_BODY = "宋体"
CN_HEAD = "黑体"
EN_FONT = "Times New Roman"


def _font(run, cn=CN_BODY, size=10.5, bold=False, color=(0, 0, 0)):
    run.font.name = EN_FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(*color)
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.append(rf)
    rf.set(qn("w:eastAsia"), cn)


def title(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(text)
    _font(r, CN_HEAD, 18, True)
    p.paragraph_format.space_after = Pt(10)


def subtitle(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(text)
    _font(r, CN_BODY, 10.5)
    p.paragraph_format.space_after = Pt(10)


def h1(doc, text):
    p = doc.add_paragraph(style="Heading 1")
    r = p.add_run(text)
    _font(r, CN_HEAD, 12, True)
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)


def h2(doc, text):
    p = doc.add_paragraph(style="Heading 2")
    r = p.add_run(text)
    _font(r, CN_HEAD, 10.5, True)
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)


def body(doc, text, indent=True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run(text)
    _font(r, CN_BODY, 10.5)
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    if indent:
        pf.first_line_indent = Pt(21)
    return p


def bullet(doc, text):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.first_line_indent = Pt(21)
    r = p.add_run("· " + text)
    _font(r, CN_BODY, 10.5)


def shade(cell, color="F2F2F2"):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), color)
    tcpr.append(shd)


def cell_text(cell, text, bold=False, align="left", cn=CN_BODY, size=10.5):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER}[align]
    r = p.add_run(text)
    _font(r, cn, size, bold)
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.first_line_indent = Pt(0)
    tcpr = cell._tc.get_or_add_tcPr()
    va = OxmlElement("w:vAlign")
    va.set(qn("w:val"), "center")
    tcpr.append(va)


def borders(table):
    tblpr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), "808080")
        b.append(e)
    tblpr.append(b)


def table(doc, headers, rows, widths=None, caption=None):
    if caption:
        cp = doc.add_paragraph()
        cr = cp.add_run(caption)
        _font(cr, CN_HEAD, 10.5, True)
        cp.paragraph_format.space_before = Pt(6)
        cp.paragraph_format.space_after = Pt(3)
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders(t)
    for i, h in enumerate(headers):
        cell_text(t.rows[0].cells[i], h, bold=True, align="center", cn=CN_HEAD)
        shade(t.rows[0].cells[i])
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cell_text(cells[i], v, align="center" if i == 0 else "left")
    for row in t.rows:
        trpr = row._tr.get_or_add_trPr()
        trpr.append(OxmlElement("w:cantSplit"))
    if widths:
        for i, w in enumerate(widths):
            for row in t.rows:
                row.cells[i].width = Cm(w)
    return t


def ref(doc, text):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.15
    pf.first_line_indent = Pt(0)
    pf.left_indent = Pt(21)
    pf.first_line_indent = Pt(-21)
    r = p.add_run(text)
    _font(r, CN_BODY, 9.5)


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.5)
    sec.bottom_margin = Cm(2.5)
    sec.left_margin = Cm(2.5)
    sec.right_margin = Cm(2.5)

    title(doc, "「知枢 KnowHub」")
    title(doc, "面向新员工的多模态 RAG 与知识图谱融合知识管理平台设计")
    subtitle(doc, "INT6164 数据库系统设计大作业报告　｜　组员 成员 1–5（姓名待补）　｜　2026 年 11 月")

    # 摘要
    h1(doc, "摘要")
    body(doc, "本项目面向中小团队内部制度文档、技术手册与项目资料分散存储、关键词检索命中率低、跨文档概念关联困难的实际问题，设计一套融合检索增强生成（RAG）与知识图谱的多模态知识管理平台「知枢 KnowHub」。平台对 PDF、Word、表格、网页与流程截图等多源文档进行统一解析、切块与元数据标注，同时建立向量索引与实体关系图谱，采用 BM25 稀疏检索、向量稠密检索与重排序相结合的混合召回路线，并通过图多跳检索补充跨文档关联上下文，最终由大模型在受限上下文内生成可溯源的回答。报告从业务需求与数据特征出发，给出端到端数据架构、多模态数据模型、向量与图存储设计、技术选型对比、数据治理与隐私保护方案，以及可落地的评估指标与权衡分析。项目以公开中文问答、段落检索与文档图像数据集作为语料与评测基准，验证检索与问答链路的可行性；报告同时分析了原型在嵌入语义能力、图谱覆盖与响应延迟上的不足及改进路径。")
    p = doc.add_paragraph()
    r = p.add_run("关键词：")
    _font(r, CN_HEAD, 10.5, True)
    r2 = p.add_run("检索增强生成；知识图谱；图数据库；多模态检索；向量数据库；数据治理")
    _font(r2, CN_BODY, 10.5)

    # 1 问题定义
    h1(doc, "1 应用场景与问题定义")
    h2(doc, "1.1 行业背景与目标用户")
    body(doc, "随着团队内部沉淀的制度文件、技术方案、会议纪要、操作手册与流程截图持续增多，员工查找知识的方式仍以文件夹浏览和关键词搜索为主。传统关系型数据库擅长结构化业务记录，却难以直接管理长文本、表格与图片等非结构化资料；单纯依靠大模型直接回答又存在知识过时、无法溯源和越权访问的风险。检索增强生成通过在生成前从内部知识库检索相关片段，把大模型的语言能力与私有知识结合起来，成为企业知识管理的主流技术路线[1][2]。")
    body(doc, "本平台的目标用户包括三类：一是新入职员工与一线业务人员，需要快速查询制度条款、术语定义与操作流程；二是知识管理员，负责文档入库、质量巡检、元数据维护与过期内容下线；三是合规与审计人员，需要核查问答的出处、权限边界与操作记录。")
    h2(doc, "1.2 具体应用问题")
    body(doc, "本项目聚焦的明确问题是：如何为内部团队构建一个可溯源、按权限可控、同时支持语义检索与跨文档关联问答的多模态知识管理数据平台。需要解决的具体痛点包括：文档格式多样导致解析不完整；纯关键词检索难以匹配同义表述与口语化提问；单一向量检索缺乏实体与版本关联能力；回答缺少出处与权限过滤；缺少对入库质量、更新链路与审计记录的管理手段。")
    h2(doc, "1.3 项目范围、假设与边界")
    body(doc, "项目范围限定在内部知识文档的入库、检索、问答与关联分析，不包含对外客服、交易处理与业务流程审批。原型从公开数据集抽取子集验证关键链路；生产架构为设计论证，不要求完成完整生产系统。报告中涉及的企业组织架构、制度条目与人员关系仅作为场景演示的假设文本，不作为真实数据源；公开数据集同时承担技术参考与评测基准，来源在数据章节逐一标注。平台不接入真实敏感个人信息，隐私章节以内部知识与脱敏场景为讨论边界。")

    # 2 需求与数据分析
    h1(doc, "2 需求与数据分析")
    h2(doc, "2.1 功能性与非功能性需求")
    body(doc, "功能性需求包括：多格式文档上传与解析；文本切块、嵌入入库与元数据标注；关键词与语义混合检索；候选片段重排序；结合图谱的多跳关联查询；受限上下文下的大模型问答与出处回溯；文档、片段与三元组的维护与下线。非功能性需求如表 1 所示。")
    table(doc,
          ["类别", "需求描述"],
          [
              ["时效性", "日常问答检索响应目标 P95 不超过 8 秒；新文档入库后分钟级可检索。"],
              ["可扩展性", "支持文档量从原型千级增长到十万级片段，存储与检索可水平扩展。"],
              ["可维护性", "解析、切块、嵌入、检索、生成各层解耦，模型与向量库可替换。"],
              ["安全合规", "文档级权限过滤、操作审计、敏感内容脱敏，内部数据不出域。"],
              ["可溯源", "每条回答可回溯到具体文档、片段与版本，支持人工核查。"],
              ["可用性", "检索与生成链路具备降级方案，模型不可用时回退到抽取式答案。"],
          ],
          widths=[3.0, 12.5],
          caption="表 1 非功能性需求")
    h2(doc, "2.2 数据来源、类型、规模与增长")
    body(doc, "平台至少识别两类以上数据来源与类型。本项目不使用本地私有样例，语料入库与评测基准均取自下列公开数据集[10-15]；原型抽取小规模子集，生产规模为基于假设的容量规划。")
    table(doc,
          ["公开数据集", "类型与规模", "在本平台中的用途", "访问入口"],
          [
              ["DuReader（百度）", "中文真实搜索问答；问题来自搜索日志、文章来自真实网页、答案人工生成", "中文文档语料入库与问答评测参考", "github.com/baidu/DuReader；arXiv:1711.05073"],
              ["MS MARCO Passage Ranking", "884 万段落、约 101 万真实问题、50.3 万人工标注段落对", "BM25 与向量检索召回基准、检索消融对比", "microsoft.github.io/msmarco/Datasets；arXiv:1611.09268"],
              ["DocVQA", "1.2 万余张扫描文档图像、5 万问答，附 OCR 转写与框坐标", "文档/截图 OCR 入库与图像类问答评测", "docvqa.org/datasets/docvqa；arXiv:2007.00398"],
              ["ChartQA", "20,882 张图表、32,719 条问答", "流程图与图表内容检索、图表问答评测", "github.com/vis-nlp/ChartQA；arXiv:2203.10244"],
              ["CN-DBpedia（复旦知识工场）", "中文通用百科知识图谱，实体—关系—属性三元组", "图谱本体与三元组样例参考", "kw.fudan.edu.cn/cndbpedia/intro"],
              ["Wikidata", "开放通用知识图谱，多语言实体与属性", "实体对齐与属性补全参考", "www.wikidata.org"],
          ],
          widths=[2.8, 4.4, 3.8, 4.5],
          caption="表 2 公开数据来源与用途")
    body(doc, "规模假设：原型阶段从上述公开数据集中抽取数百至数千片段的子集验证链路；设计目标按单团队 1–3 万份文档、数十万片段规划，文档以每月百分之五至百分之十的速度增长；图片 OCR 文本与三元组随文档增量更新。各数据集使用前核对其许可条款，仅限课程作业与学术评测用途。")
    h2(doc, "2.3 数据生命周期与访问模式")
    body(doc, "数据生命周期包括：采集上传、解析清洗、切块与标注、入库（向量库、关系库、图数据库）、检索消费、版本更新与过期下线。主要访问模式有三类：一是一次性写入、多次检索的文档与片段；二是高频访问的制度条款与热门问答，适合缓存；三是多跳关系查询，沿实体与版本边遍历。查询以短文本问句为主，并发读多写少，写入为批量离线或准实时索引。")
    h2(doc, "2.4 关键利益相关者")
    body(doc, "业务员工关注回答准确性与出处；知识管理员关注入库质量、元数据完整与内容时效；合规审计关注权限边界、访问留痕与敏感信息处理；平台运维关注成本、延迟与可用性。不同角色的诉求在权限设计与评估指标中分别体现。")

    # 3 架构
    h1(doc, "3 系统与数据架构设计")
    h2(doc, "3.1 总体架构")
    body(doc, "平台采用分层架构，自上而下分为消费层、服务层、存储层、处理层与采集接入层。采集接入层负责文档上传、格式识别与多格式解析；处理层负责清洗、切块、嵌入、实体与关系抽取、元数据标注；存储层分别保存原始文件、结构化元数据、向量索引与图谱；服务层提供混合检索、图谱查询、问答生成与权限过滤；消费层提供问答接口与管理、审计界面。各层通过明确的数据契约解耦，便于单独替换模型或存储组件。")
    h2(doc, "3.2 数据流")
    body(doc, "写入链路：原始文档进入解析器，提取正文、表格与图片 OCR 文本；经清洗后按段落、句子与定长策略切块并保留重叠；片段写入关系库与向量库，同时由抽取模块生成实体与关系三元组写入图数据库；元数据记录来源、版本、责任人与权限标签。读取链路：用户提问经查询理解后并行发起 BM25 稀疏召回与向量稠密召回，图谱侧按识别出的实体做邻居扩展；候选片段融合去重后由重排序模型打分，结合图谱上下文拼装受限上下文，交由大模型生成带出处的回答；全过程写入审计日志。")
    h2(doc, "3.3 核心组件及其职责")
    bullet(doc, "解析组件：支持 PDF、TXT/Markdown、DOCX、HTML、XLSX 与图片 OCR，输出统一文本与解析告警。")
    bullet(doc, "切块组件：按段落优先、句子次之、定长兜底的策略切块，保留重叠与片段元数据。")
    bullet(doc, "检索组件：BM25 与向量双路召回，融合去重后由交叉编码器重排序，输出带分数的候选片段。")
    bullet(doc, "图谱组件：维护实体、关系与属性，支持多跳遍历与实体邻居扩展。")
    bullet(doc, "生成组件：调用 OpenAI 兼容的大模型接口，上下文不足时回退到抽取式答案。")
    bullet(doc, "治理组件：元数据登记、质量校验、权限标签与审计留痕。")
    h2(doc, "3.4 部署策略")
    body(doc, "原型采用本地单机部署：文件存储于本地目录，向量库使用嵌入式 Chroma，图谱原型使用内存图结构，大模型通过兼容接口调用。生产设计支持私有化或私有云部署：原始文件与元数据存储于对象存储与关系库，向量库与图数据库独立部署，嵌入与重排模型可本地推理或调用内部模型服务；敏感知识不出企业内网，外部模型调用需经脱敏与网关审批。")

    # 4 数据模型
    h1(doc, "4 数据模型与数据库设计")
    h2(doc, "4.1 核心实体与关系模式")
    body(doc, "结构化元数据由关系型数据库管理，核心实体包括文档、片段、用户、权限与审计记录。主要关系模式如表 3 所示，下划线标注主键，外键在说明中给出。")
    table(doc,
          ["关系表", "主要属性", "说明"],
          [
              ["Document", "doc_id(PK)、title、doc_type、dept、owner、version、status、source_path、content_hash、created_at、updated_at", "文档主表，记录版本、责任人与状态"],
              ["Chunk", "chunk_id(PK)、doc_id(FK)、chunk_index、text、embedding_ref、metadata、chunk_len", "片段表，关联向量与元数据"],
              ["User", "user_id(PK)、name、role、dept", "用户与角色"],
              ["Permission", "perm_id(PK)、user_id(FK)、doc_id(FK)、action", "文档级访问授权"],
              ["AuditLog", "log_id(PK)、user_id(FK)、query、retrieved_doc_ids、answer_ref、created_at", "查询与命中出处审计"],
          ],
          widths=[2.6, 7.4, 5.5],
          caption="表 3 关系模式核心表")
    h2(doc, "4.2 文档与切块结构")
    body(doc, "每个片段以 JSON 记录保存，字段包括 chunk_id、source_name、source_path、source_type、chunk_index、text 与 metadata；metadata 继承文档的格式、页数、编码、解析告警与切块参数，并记录权限标签。该结构作为原型实现与设计模型对齐的统一记录格式。")
    h2(doc, "4.3 向量索引设计")
    body(doc, "向量库以片段为单位建立稠密索引，采用余弦相似度度量；嵌入模型规划使用多语言长文本嵌入模型 bge-m3，原型阶段为保证离线可用使用本地哈希嵌入兜底。索引按部门或知识域划分为不同集合，热门片段与高频查询结果进入缓存；冷历史文档保留原文与元数据，向量可按策略降精度或重建。")
    h2(doc, "4.4 知识图谱与图模型")
    body(doc, "知识图谱以属性图方式组织，节点表示实体，边表示实体间关系，节点与边均可携带属性。引入图谱的目的是弥补向量检索只按片段相似度匹配、缺乏全局实体与版本关联的不足：当问题涉及某术语出现在哪些文档、被哪些制度引用、由哪个部门负责、新旧版本如何接替时，图多跳遍历比片段相似度更直接[3][5]。")
    body(doc, "本体（schema）设计如表 4 所示。节点类型包括文档、章节、术语、部门、责任人与版本；关系类型包括包含、定义、引用、负责、接替与相关联。")
    table(doc,
          ["节点类型", "关键属性", "关系类型", "关系语义"],
          [
              ["Document 文档", "doc_id、title、version、status、dept", "CONTAINS", "文档包含章节"],
              ["Section 章节", "section_id、title、order", "DEFINES", "章节定义术语"],
              ["Term 术语", "term_id、canonical_name、aliases", "REFERENCES", "章节/术语引用另一术语"],
              ["Department 部门", "dept_id、name", "RESPONSIBLE_FOR", "部门负责文档"],
              ["Person 责任人", "person_id、name、role", "SUPERSEDES", "新版本接替旧版本"],
              ["Version 版本", "version_id、doc_id、issued_at", "RELATED_TO", "术语间相关联"],
          ],
          widths=[3.0, 4.6, 2.8, 5.1],
          caption="表 4 图谱节点与关系 Schema")
    body(doc, "示例三元组：（《新人入职手册》，CONTAINS，“账号开通”章节）；（“账号开通”章节，DEFINES，“统一身份认证”术语）；（信息部，RESPONSIBLE_FOR，《新人入职手册》）；（《新人入职手册》V2，SUPERSEDES，《新人入职手册》V1）。图谱构建流水线为：文档解析后经规则与大模型结合抽取实体与关系，做实体对齐与消歧，人工或规则校对后写入图数据库；文档更新时同步增删相关三元组并保留版本边。")
    body(doc, "典型图查询（Cypher 风格）示例如下：")
    bullet(doc, "查询某术语关联的所有文档与版本：MATCH (t:Term {name:$term})<-[:DEFINES]-(s:Section)-[:CONTAINS]->(d:Document) RETURN d.title, d.version")
    bullet(doc, "查询某部门负责的文档及其接替关系：MATCH (dep:Department {name:$dept})-[:RESPONSIBLE_FOR]->(d:Document) OPTIONAL MATCH (d)-[:SUPERSEDES]->(old) RETURN d.title, old.title")
    bullet(doc, "沿引用边扩展相关术语：MATCH (t:Term {name:$term})-[:RELATED_TO|REFERENCES]-(x:Term) RETURN DISTINCT x.name")
    h2(doc, "4.5 分区、分片、索引、缓存与冷热分层")
    body(doc, "关系库按部门与文档状态做逻辑分区，审计日志按时间分区；向量库按知识域划分集合，数据量增长后按分片水平扩展；图数据库按实体类型与社区划分子图，支撑多跳遍历。缓存层存放热门片段、高频问答结果与嵌入向量。冷热分层上，近期高频文档为热数据，常驻向量库与缓存；归档历史文档转为冷数据保存于对象存储，仅保留元数据与必要索引，需要时再重建向量。")
    h2(doc, "4.6 典型查询与业务操作示例")
    bullet(doc, "场景一（语义问答）：新员工询问“统一身份认证是什么、在哪份制度里”，系统并行召回相关片段，重排序后结合上下文生成回答，并回链文档与章节出处。")
    bullet(doc, "场景二（多跳关联）：追问“这个术语在新旧版本里有没有变化、由哪个部门维护”，图谱沿术语—章节—文档—版本—部门边遍历，返回版本接替与责任部门。")
    bullet(doc, "场景三（截图检索）：流程截图经 OCR 转为文本入库，用户用自然语言描述流程步骤即可检索到对应截图所在文档。")

    # 5 技术选型
    h1(doc, "5 技术选型与设计论证")
    h2(doc, "5.1 候选技术比较")
    body(doc, "围绕存储、检索与图谱三条主线，对候选技术进行比较，结果如表 5 所示。选型以原型可落地、生产可演进为原则，不片面追求热门组件。")
    table(doc,
          ["技术领域", "候选方案", "优势", "局限", "本项目选择"],
          [
              ["向量数据库", "Chroma / Milvus / Qdrant", "Chroma 轻量嵌入式适合原型；Milvus、Qdrant 支持分布式与大规模", "Chroma 不适合超大规模集群；分布式组件运维成本更高", "原型 Chroma，生产可演进 Milvus 或 Qdrant"],
              ["检索方式", "纯向量 / 纯 BM25 / 混合+重排", "向量擅长语义近似；BM25 擅长关键词精确命中；混合互补", "混合链路更复杂，重排序增加延迟", "BM25+向量混合召回，交叉编码器重排序"],
              ["嵌入与重排", "本地哈希嵌入 / bge-m3 + bge-reranker", "哈希嵌入零依赖离线可用；bge-m3 多语言长文本语义更强", "哈希嵌入语义能力弱；模型推理占用资源", "原型哈希兜底，规划 bge-m3 嵌入与 bge-reranker 重排"],
              ["图数据库", "Neo4j / NebulaGraph / JanusGraph / networkx", "Neo4j 生态成熟、Cypher 易用；NebulaGraph 分布式扩展；networkx 适合原型", "单机图库难扩到超大规模；分布式组件成本高", "原型 networkx，起步 Neo4j 社区版，超大规模再评估 NebulaGraph"],
              ["元数据存储", "PostgreSQL / MySQL", "事务成熟、权限与审计表结构清晰", "不适合非结构化与向量存储", "PostgreSQL 保存元数据、权限与审计"],
              ["大模型接口", "OpenAI 兼容私有部署模型 / 云端模型", "兼容接口可替换；私有化满足数据不出域", "云端模型存在数据出境与合规约束", "优先内部兼容接口，敏感知识走私有化模型"],
          ],
          widths=[2.2, 3.0, 3.6, 3.2, 3.5],
          caption="表 5 技术选型对比")
    h2(doc, "5.2 最终选型与理由")
    body(doc, "原型沿用现有技术栈：FastAPI 提供接口，PyMuPDF/pypdf、python-docx、openpyxl 与 OCR 组件完成多格式解析，Chroma 作为向量库，rank_bm25 提供稀疏检索，CrossEncoder 完成重排序，大模型走 OpenAI 兼容接口。设计阶段引入图数据库管理实体关系，元数据与审计落在关系库。选择混合检索是因为内部制度提问既包含术语、编号等精确词，也包含口语化语义描述，单一路召回均有盲区；选择属性图图库起步是因为团队规模与数据量适中，Cypher 查询直观、社区资料丰富，后续规模扩大再向分布式图库迁移。")
    h2(doc, "5.3 对性能、可扩展性、一致性、可维护性与成本的影响")
    body(doc, "混合召回与重排序提高了召回质量，但增加了计算环节与延迟；嵌入与重排模型本地化会带来显存与算力成本。分层解耦使各组件可独立替换，提升可维护性，但也增加了链路复杂度。关系库承担元数据与权限，强调事务一致性；向量与图谱为派生索引，允许最终一致，通过重建与校对机制收敛。成本方面，原型以本地开源组件为主，生产阶段的主要开销在模型推理、向量存储与图数据库运维，可通过冷热分层、缓存与异步索引控制。")

    # 6 治理安全隐私
    h1(doc, "6 数据治理、安全、隐私与伦理")
    h2(doc, "6.1 数据质量管理")
    body(doc, "入库环节校验文档完整性、编码与解析告警，检测重复文档与过短片段；在公开数据集子集上建立检索评测集做回归，跟踪 Hit@k、MRR 与关键词覆盖等检索质量指标；知识管理员定期抽检回答与出处，对过期、冲突内容标记下线。文本问答类以 DuReader、MS MARCO 段落子集为基线，文档图像类参考 DocVQA、ChartQA 的问答准确率指标，作为后续质量对比起点。")
    h2(doc, "6.2 元数据、数据目录与数据血缘")
    body(doc, "元数据记录文档来源、格式、版本、责任人、权限标签与切块参数；数据目录支持按部门、类型、术语检索文档。血缘链路记录原始文档到章节、片段、向量与三元组的派生关系，文档更新或下线时可追溯影响的索引与图谱节点，支撑问题定位与合规审查。")
    h2(doc, "6.3 身份认证、访问控制、加密与审计")
    body(doc, "平台接入统一身份认证，采用基于角色的访问控制并细化到文档级权限；检索时先按用户权限过滤候选文档，避免越权片段进入上下文。传输链路使用加密通道，敏感字段存储加密；审计日志记录查询人、问题、命中文档与时间，支持事后追溯。")
    h2(doc, "6.4 隐私保护、数据主权与合规")
    body(doc, "内部知识以工作必要为限收集，不接入与业务无关的个人信息；入库前对敏感字段做识别与脱敏。涉及统计画像等场景可评估差分隐私等隐私增强技术的适用条件，在精度与隐私之间权衡[9]。私有化部署保证内部数据不出域；调用外部模型前须经网关审查与脱敏，明确数据留存与使用边界。")
    h2(doc, "6.5 伦理与公平性")
    body(doc, "回答必须基于检索到的出处，上下文不足时明确声明而非臆造；对不同部门、岗位的知识保持可检索的公平性，避免热门文档过度挤压小众文档；建立人工复核通道，防止错误或过时知识被大模型放大传播。")

    # 7 评估与权衡
    h1(doc, "7 评估计划与设计权衡")
    h2(doc, "7.1 评估指标")
    table(doc,
          ["维度", "指标", "口径"],
          [
              ["检索质量", "Hit@1/3/5、MRR@5、召回率、精确率", "基于标注评测集计算候选片段命中排序情况"],
              ["回答质量", "Token F1、关键词覆盖率、可溯源率、人工满意度", "对比参考答案与出处覆盖"],
              ["性能", "P50/P95 响应延迟、吞吐量、索引构建时长", "压测与批量问答记录"],
              ["成本", "存储占用、模型推理调用量、运维复杂度", "按文档量与查询量估算"],
              ["安全治理", "权限拦截正确率、审计完整率、敏感信息检出率", "权限用例与脱敏抽检"],
          ],
          widths=[2.6, 5.4, 7.5],
          caption="表 6 评估指标")
    h2(doc, "7.2 实验与基准方案")
    body(doc, "在 DuReader 与 MS MARCO 段落子集上构建检索评测集做回归基线，文档图像子集取自 DocVQA 与 ChartQA；设计消融对比：纯向量、纯 BM25、混合召回、混合加重排序、混合加图谱扩展，比较检索质量与延迟。容量基准按公开文档量梯度增长，记录延迟、吞吐与存储变化；用户评估邀请员工与管理员两组被试完成典型任务，收集准确性、可用性与信任度反馈。")
    h2(doc, "7.3 关键设计权衡")
    bullet(doc, "语义召回与精确命中：向量检索覆盖同义表述，BM25 保证编号与术语精确匹配，混合路线以复杂度换取召回鲁棒性。")
    bullet(doc, "集中式与分布式：原型集中式部署成本低、易调试；数据规模扩大后向量与图库需分布式扩展，代价是运维复杂度上升。")
    bullet(doc, "共享价值与隐私保护：知识聚合提升检索效率，权限过滤与脱敏限制可见范围，在价值与合规之间取平衡。")
    bullet(doc, "灵活模式与质量治理：自由切块与灵活 Schema 便于接入多格式文档，但需要元数据与血缘治理兜底，避免质量失控。")
    bullet(doc, "实时性与成本：准实时索引与缓存改善响应体验，模型推理与重排序带来算力成本，通过分层与异步处理控制。")
    h2(doc, "7.4 风险、局限性与改进方向")
    body(doc, "当前原型仅使用公开数据集的小规模子集，嵌入为本地哈希方法，语义表达能力有限；图谱尚停留在设计与原型阶段，实体抽取质量依赖模型与人工校对；端到端链路受模型推理与重排序影响，延迟存在优化空间。改进方向包括：替换为 bge-m3 真实嵌入、引入异步索引与结果缓存、补全图谱抽取与校对流程、在公开基准上建立持续评测与回归机制。若后续图谱覆盖率不足或维护成本过高，可退化为仅对高频核心术语建图，控制投入范围。")

    # 8 分工
    h1(doc, "8 小组分工说明")
    body(doc, "小组共 5 人，每人独立负责一块内容，章节归属互不交叉，分工与主笔章节如表 7；每位成员的具体姓名在提交前替换。")
    table(doc,
          ["成员", "负责部分", "对应章节与交付"],
          [
              ["成员 1", "场景与需求", "第 1、2 章：应用场景与问题定义、功能/非功能需求、公开数据来源与规模假设、访问模式与利益相关者分析"],
              ["成员 2", "系统架构与选型", "第 3、5 章：总体架构、数据流、部署策略、技术选型对比与权衡论证"],
              ["成员 3", "数据模型与存储", "第 4 章模型部分：关系/文档/向量模型、分区分片缓存与冷热分层、典型查询设计"],
              ["成员 4", "知识图谱与图数据库", "第 4 章图谱部分：本体 schema、三元组与 Cypher 样例、图库选型、GraphRAG 融合流程"],
              ["成员 5", "治理评估与路演", "第 6、7 章及路演材料：治理/安全/隐私/伦理、评估指标与公开基准方案、权衡分析、路演 PPT"],
          ],
          widths=[2.2, 3.2, 10.1],
          caption="表 7 小组成员分工与贡献")

    # 参考文献
    h1(doc, "参考文献")
    refs = [
        "[1] Lewis P, Perez E, Piktus A, et al. Retrieval-augmented generation for knowledge-intensive NLP tasks[C]//Advances in Neural Information Processing Systems. 2020, 33: 9459-9474. arXiv:2005.11401.",
        "[2] Gao Y, Xiong Y, Gao X, et al. Retrieval-augmented generation for large language models: a survey[EB/OL]. arXiv:2312.10997, 2023.",
        "[3] Edge D, Trinh H, Cheng N, et al. From local to global: a GraphRAG approach to query-focused summarization[EB/OL]. arXiv:2404.16130, 2024.",
        "[4] Chen J, Xiao S, Zhang P, et al. BGE M3-Embedding: multi-lingual, multi-functionality, multi-granularity text embeddings through self-knowledge distillation[EB/OL]. arXiv:2402.03216, 2024.",
        "[5] Hogan A, Blomqvist E, Cochez M, et al. Knowledge graphs[J]. ACM Computing Surveys, 2021, 54(4): 71:1-71:37. arXiv:2003.02320.",
        "[6] ChromaDB. Chroma documentation[EB/OL]. https://docs.trychroma.com/.",
        "[7] Neo4j. Neo4j documentation[EB/OL]. https://neo4j.com/docs/.",
        "[8] NebulaGraph. NebulaGraph documentation[EB/OL]. https://docs.nebula-graph.com.cn/.",
        "[9] Dwork C. Differential privacy[C]//Proceedings of the 33rd International Colloquium on Automata, Languages and Programming. Berlin: Springer, 2006: 1-12.",
        "[10] Bajaj P, Campos D, Craswell N, et al. MS MARCO: a human generated machine reading comprehension dataset[EB/OL]. arXiv:1611.09268, 2016. https://microsoft.github.io/msmarco/Datasets.",
        "[11] He W, Liu K, Liu J, et al. DuReader: a Chinese machine reading comprehension dataset from real-world applications[C]//Proceedings of the MRQA Workshop at ACL 2018. arXiv:1711.05073. https://github.com/baidu/DuReader.",
        "[12] Mathew M, Karatzas D, Jawahar C V. DocVQA: a dataset for VQA on document images[C]//Proceedings of the IEEE/CVF Winter Conference on Applications of Computer Vision. 2021: 2200-2209. arXiv:2007.00398. https://www.docvqa.org/datasets/docvqa.",
        "[13] Masry A, Do Xuan L, Tan C, et al. ChartQA: a benchmark for question answering about charts with visual and logical reasoning[C]//Proceedings of the 60th Annual Meeting of the Association for Computational Linguistics. 2022. arXiv:2203.10244. https://github.com/vis-nlp/ChartQA.",
        "[14] 复旦大学知识工场. CN-DBpedia 中文通用百科知识图谱[EB/OL]. http://kw.fudan.edu.cn/cndbpedia/intro/.",
        "[15] Wikimedia Foundation. Wikidata[EB/OL]. https://www.wikidata.org/.",
    ]
    for r in refs:
        ref(doc, r)

    doc.save(OUT)
    print("saved:", OUT)


if __name__ == "__main__":
    main()
