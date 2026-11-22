# -*- coding: utf-8 -*-
"""生成「知枢 KnowHub」路演汇报 PPT（本地 .pptx，16:9）。"""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn

OUT = Path(r"E:\projects\multimodal-rag-platform\docs\INT6164大作业\路演汇报_知枢KnowHub.pptx")

PRIMARY = RGBColor(0x1F, 0x4E, 0x5F)
ACCENT = RGBColor(0x2E, 0x8B, 0x8B)
LIGHT = RGBColor(0xF2, 0xF6, 0xF7)
GRAY = RGBColor(0x59, 0x59, 0x59)
DARK = RGBColor(0x26, 0x26, 0x26)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "微软雅黑"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def _set_ea(run, name=FONT):
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        rPr.append(ea)
    ea.set("typeface", name)


def style_run(run, size=18, bold=False, color=DARK, font=FONT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = font
    _set_ea(run, font)


def add_text(slide, x, y, w, h, lines, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    """lines: list of dict(text, size, bold, color, level, space)"""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ln.get("align", align)
        p.level = ln.get("level", 0)
        if ln.get("space") is not None:
            p.space_after = Pt(ln["space"])
        r = p.add_run()
        r.text = ln["text"]
        style_run(r, ln.get("size", 18), ln.get("bold", False), ln.get("color", DARK))
    return tb


def add_rect(slide, x, y, w, h, fill=PRIMARY, line=None):
    sp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sp.fill.solid()
    sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(0.75)
    sp.shadow.inherit = False
    return sp


def slide_header(slide, title, idx):
    add_rect(slide, 0, 0, 13.333, 1.15, fill=PRIMARY)
    add_rect(slide, 0, 1.15, 13.333, 0.08, fill=ACCENT)
    add_text(slide, 0.5, 0.18, 11.5, 0.8,
             [{"text": title, "size": 26, "bold": True, "color": WHITE}],
             anchor=MSO_ANCHOR.MIDDLE)
    add_text(slide, 12.2, 0.18, 0.9, 0.8,
             [{"text": f"{idx:02d}", "size": 18, "bold": True, "color": WHITE, "align": PP_ALIGN.RIGHT}],
             anchor=MSO_ANCHOR.MIDDLE)


def notes(slide, text):
    n = slide.notes_slide.notes_text_frame
    n.text = text


def bullet_slide(title, idx, bullets, note, two_col=False):
    s = prs.slides.add_slide(BLANK)
    slide_header(s, title, idx)
    if two_col:
        half = (len(bullets) + 1) // 2
        cols = [bullets[:half], bullets[half:]]
        for ci, col in enumerate(cols):
            x = 0.6 + ci * 6.2
            lines = []
            for b in col:
                lines.append({"text": "· " + b, "size": 16, "color": DARK, "space": 10, "level": 0})
            add_text(s, x, 1.6, 5.9, 5.2, lines)
    else:
        lines = [{"text": "· " + b, "size": 17, "color": DARK, "space": 12} for b in bullets]
        add_text(s, 0.8, 1.7, 11.7, 5.2, lines)
    notes(s, note)
    return s


# 1 封面
s = prs.slides.add_slide(BLANK)
add_rect(s, 0, 0, 13.333, 7.5, fill=PRIMARY)
add_rect(s, 1.2, 3.05, 2.2, 0.12, fill=ACCENT)
add_text(s, 1.2, 2.0, 11, 1.2, [{"text": "「知枢 KnowHub」", "size": 44, "bold": True, "color": WHITE}])
add_text(s, 1.2, 3.4, 11, 1.2,
         [{"text": "面向新员工的多模态 RAG 与知识图谱融合知识管理平台设计", "size": 24, "color": WHITE}])
add_text(s, 1.2, 5.6, 11, 0.8,
         [{"text": "INT6164 数据库系统设计大作业　｜　小组汇报　｜　2026 年 11 月", "size": 16, "color": LIGHT}])
notes(s, "各位老师好，我们小组汇报的题目是「知枢 KnowHub」，一个融合检索增强生成与知识图谱的多模态企业知识管理平台。本次汇报围绕解决什么问题、谁来用、数据挑战、架构方案、治理与评估几个方面展开。")

# 2 问题与背景
bullet_slide("一、我们要解决什么问题", 2, [
    "内部制度、技术手册、会议纪要、流程截图持续增多，查找仍依赖文件夹浏览与关键词搜索",
    "关系型数据库擅长结构化记录，难以直接管理长文本、表格与图片等非结构化资料",
    "大模型直接回答存在知识过时、无法溯源、越权访问等风险",
    "痛点：格式杂、同义表述匹配差、缺实体与版本关联、回答无出处、缺少质量与审计管理",
    "RAG 在生成前检索内部片段，把大模型语言能力与私有知识结合，是企业知识管理的主流路线",
], "先看背景：内部文档越来越多，但检索方式落后。传统数据库管不好非结构化资料，直接用大模型又有过时和越权风险。我们用 RAG 路线，在生成前先检索内部知识，保证回答有据可依。", two_col=True)

# 3 目标用户与价值
bullet_slide("二、谁使用，价值是什么", 3, [
    "新员工与业务人员：快速查询制度条款、术语定义与操作流程，回答附带出处",
    "知识管理员：负责文档入库、质量巡检、元数据维护与过期内容下线",
    "合规与审计人员：核查问答出处、权限边界与操作记录",
    "核心价值：缩短查找知识的时间，提高回答可溯源性与合规性，降低新人上手成本",
], "平台有三类用户：一线员工要准确和出处，管理员要质量和时效，审计要留痕和边界。整体价值是让内部知识找得到、信得过、管得住。")

# 4 数据挑战
bullet_slide("三、数据来源与挑战", 4, [
    "公开数据集：DuReader、MS MARCO 用于文本问答与段落检索；DocVQA、ChartQA 用于文档图像与图表",
    "图谱参考：CN-DBpedia、Wikidata 提供实体关系三元组与实体对齐参考",
    "多源多模态：文本问答、段落检索、扫描文档图像、图表，图像经 OCR 转文本入库",
    "规模假设：原型取公开子集（数百至数千片段）；规划单团队 1–3 万份文档、数十万片段",
    "质量与权限：解析告警、重复与过期内容识别；文档级授权、敏感脱敏、内部数据不出域",
], "数据全部来自公开数据集：文本类用 DuReader 和 MS MARCO，图像类用 DocVQA 和 ChartQA，图谱参考 CN-DBpedia 与 Wikidata；不使用本地私有样例。生产规模是明确标注的容量假设。", two_col=True)

# 5 总体架构
s = prs.slides.add_slide(BLANK)
slide_header(s, "四、总体架构：五层分层设计", 5)
layers = [
    ("消费层", "问答接口　·　管理后台　·　审计面板"),
    ("服务层", "混合检索　·　图谱查询　·　问答生成　·　权限过滤"),
    ("存储层", "对象存储　·　关系库　·　向量库　·　图数据库　·　缓存"),
    ("处理层", "清洗切块　·　嵌入　·　实体关系抽取　·　元数据标注"),
    ("采集层", "文档上传　·　格式识别　·　多格式解析与 OCR"),
]
y = 1.55
for i, (name, desc) in enumerate(layers):
    fill = PRIMARY if i % 2 == 0 else ACCENT
    add_rect(s, 0.8, y, 2.6, 0.92, fill=fill)
    add_text(s, 0.8, y, 2.6, 0.92, [{"text": name, "size": 18, "bold": True, "color": WHITE, "align": PP_ALIGN.CENTER}], anchor=MSO_ANCHOR.MIDDLE)
    add_rect(s, 3.6, y, 8.9, 0.92, fill=LIGHT)
    add_text(s, 3.85, y, 8.5, 0.92, [{"text": desc, "size": 16, "color": DARK}], anchor=MSO_ANCHOR.MIDDLE)
    y += 1.05
notes(s, "架构分五层：采集层负责解析，处理层做切块、嵌入和图谱抽取，存储层分设对象、关系、向量和图数据库，服务层做检索、问答和权限过滤，最上面是各类消费入口。各层解耦，组件可以单独替换。")

# 6 数据流
s = prs.slides.add_slide(BLANK)
slide_header(s, "五、数据流：写入与读取链路", 6)
add_rect(s, 0.8, 1.6, 5.7, 0.6, fill=PRIMARY)
add_text(s, 0.8, 1.6, 5.7, 0.6, [{"text": "写入链路", "size": 18, "bold": True, "color": WHITE, "align": PP_ALIGN.CENTER}], anchor=MSO_ANCHOR.MIDDLE)
add_text(s, 0.8, 2.4, 5.7, 4.2, [
    {"text": "· 文档上传与格式识别", "size": 15, "space": 10},
    {"text": "· 解析正文、表格与 OCR 文本", "size": 15, "space": 10},
    {"text": "· 清洗、切块、保留重叠与元数据", "size": 15, "space": 10},
    {"text": "· 片段写入关系库与向量库", "size": 15, "space": 10},
    {"text": "· 抽取实体关系三元组入图数据库", "size": 15, "space": 10},
    {"text": "· 记录版本、责任人与权限标签", "size": 15, "space": 10},
])
add_rect(s, 6.8, 1.6, 5.7, 0.6, fill=ACCENT)
add_text(s, 6.8, 1.6, 5.7, 0.6, [{"text": "读取链路", "size": 18, "bold": True, "color": WHITE, "align": PP_ALIGN.CENTER}], anchor=MSO_ANCHOR.MIDDLE)
add_text(s, 6.8, 2.4, 5.7, 4.2, [
    {"text": "· 提问经查询理解，双路并行召回", "size": 15, "space": 10},
    {"text": "· BM25 稀疏召回 + 向量稠密召回", "size": 15, "space": 10},
    {"text": "· 图谱按实体做邻居扩展", "size": 15, "space": 10},
    {"text": "· 融合去重后交叉编码器重排序", "size": 15, "space": 10},
    {"text": "· 拼装受限上下文，大模型生成带出处回答", "size": 15, "space": 10},
    {"text": "· 全过程写入审计日志", "size": 15, "space": 10},
])
notes(s, "写入链路把文档解析切块后分别落到向量库和图库，元数据进关系库。读取链路先双路召回，再从图谱扩展关联实体，重排后拼上下文交给大模型，最后留审计记录。")

# 7 数据模型
bullet_slide("六、数据模型与多存储分工", 7, [
    "关系库：Document、Chunk、User、Permission、AuditLog，管理元数据、权限与审计",
    "文档切块：JSON 记录保存 chunk_id、来源、正文、元数据与权限标签",
    "向量索引：片段稠密向量，余弦相似度，按知识域划分集合",
    "图模型：文档、章节、术语、部门、责任人、版本节点与关系边",
    "冷热分层：热数据常驻索引与缓存，归档文档转对象存储，必要时重建向量",
], "数据按类型分存：结构化元数据和权限审计进关系库，片段进向量库，实体关系进图库，原文进对象存储。冷热分层控制成本。")

# 8 知识图谱
s = prs.slides.add_slide(BLANK)
slide_header(s, "七、知识图谱与图数据库设计", 8)
add_text(s, 0.8, 1.45, 11.7, 0.7, [
    {"text": "目的：弥补向量检索缺乏全局实体与版本关联的不足，支持术语—文档—版本—部门多跳查询", "size": 16, "color": DARK}])
rows = [
    ["节点类型", "关系类型", "关系语义"],
    ["Document 文档", "CONTAINS", "文档包含章节"],
    ["Section 章节", "DEFINES / REFERENCES", "定义术语 / 引用术语"],
    ["Term 术语", "RESPONSIBLE_FOR", "部门负责文档"],
    ["Department / Person", "SUPERSEDES", "新版本接替旧版本"],
]
tbl = s.shapes.add_table(len(rows), 3, Inches(0.8), Inches(2.25), Inches(7.2), Inches(2.6)).table
tbl.columns[0].width = Inches(2.6)
tbl.columns[1].width = Inches(2.4)
tbl.columns[2].width = Inches(2.2)
for r in range(len(rows)):
    for c in range(3):
        cell = tbl.cell(r, c)
        cell.text = rows[r][c]
        para = cell.text_frame.paragraphs[0]
        run = para.runs[0]
        style_run(run, 13, bold=(r == 0), color=WHITE if r == 0 else DARK)
        cell.fill.solid()
        cell.fill.fore_color.rgb = PRIMARY if r == 0 else LIGHT
add_text(s, 8.3, 2.25, 4.3, 3.0, [
    {"text": "示例三元组", "size": 15, "bold": True, "color": PRIMARY, "space": 8},
    {"text": "（新人入职手册，CONTAINS，账号开通章节）", "size": 13, "space": 8},
    {"text": "（账号开通章节，DEFINES，统一身份认证术语）", "size": 13, "space": 8},
    {"text": "（信息部，RESPONSIBLE_FOR，入职手册）", "size": 13, "space": 8},
    {"text": "（手册 V2，SUPERSEDES，手册 V1）", "size": 13, "space": 12},
    {"text": "图库选型：原型 networkx，起步 Neo4j 社区版，超大规模再评估 NebulaGraph", "size": 13, "color": GRAY},
])
notes(s, "图谱用属性图建模，节点是文档、章节、术语、部门、责任人和版本，边表达包含、定义、引用、负责、接替等关系。选型上原型用 networkx 验证，生产起步用 Neo4j，数据量再扩大考虑分布式的 NebulaGraph。")

# 9 混合检索 GraphRAG
bullet_slide("八、混合检索与 GraphRAG 融合", 9, [
    "BM25 保证术语、编号等精确命中，向量检索覆盖同义与口语化语义",
    "双路候选融合去重，CrossEncoder 交叉编码器重排序加权",
    "图谱按识别实体做邻居扩展，补充跨文档版本与责任关联",
    "查询路由：实体明确的问题走图多跳，语义模糊的问题走向量召回",
    "上下文融合向量片段与图关系，回答保留出处可溯源",
    "评测在 DuReader/MS MARCO 子集与 DocVQA/ChartQA 图像子集上进行",
], "检索采用混合路线：BM25 管精确，向量管语义，重排模型排序，图谱补关联。实体明确的问题优先走图，语义模糊的走向量。评测在公开数据集子集上开展。", two_col=True)

# 10 治理安全隐私
bullet_slide("九、治理、安全与隐私", 10, [
    "质量：入库完整性校验、重复检测、评测集回归、人工抽检与过期下线",
    "元数据与血缘：文档—章节—片段—向量—三元组派生关系可追溯",
    "安全：统一认证、RBAC 文档级权限、检索前过滤、传输与存储加密、审计留痕",
    "隐私：敏感字段脱敏，可选差分隐私；私有化部署，外部模型调用经网关审查",
    "伦理：上下文不足明确声明不臆造，出处可核，防止错误知识被放大",
], "治理分四块：质量有评测和抽检，元数据和血缘可追溯，安全做到认证、权限过滤和审计，隐私靠脱敏、私有化和网关审查。伦理上要求模型不臆造、可溯源。", two_col=True)

# 11 评估与权衡
s = prs.slides.add_slide(BLANK)
slide_header(s, "十、评估方案与关键权衡", 11)
add_text(s, 0.8, 1.4, 6.0, 0.5, [{"text": "评估指标", "size": 16, "bold": True, "color": PRIMARY}])
add_text(s, 0.8, 1.95, 6.0, 4.5, [
    {"text": "· 检索：Hit@1/3/5、MRR、召回率、精确率", "size": 14, "space": 9},
    {"text": "· 回答：Token F1、关键词覆盖、可溯源率、满意度", "size": 14, "space": 9},
    {"text": "· 性能：P50/P95 延迟、吞吐量、索引时长", "size": 14, "space": 9},
    {"text": "· 成本：存储、推理调用量、运维复杂度", "size": 14, "space": 9},
    {"text": "· 安全：权限拦截正确率、审计完整率、脱敏检出率", "size": 14, "space": 9},
])
add_text(s, 7.1, 1.4, 5.4, 0.5, [{"text": "关键权衡", "size": 16, "bold": True, "color": PRIMARY}])
add_text(s, 7.1, 1.95, 5.4, 4.5, [
    {"text": "· 语义召回 ↔ 关键词精确命中", "size": 14, "space": 9},
    {"text": "· 集中式 ↔ 分布式扩展", "size": 14, "space": 9},
    {"text": "· 知识共享价值 ↔ 隐私保护", "size": 14, "space": 9},
    {"text": "· 灵活模式 ↔ 数据质量治理", "size": 14, "space": 9},
    {"text": "· 实时性 ↔ 推理与索引成本", "size": 14, "space": 9},
])
notes(s, "评估覆盖检索质量、回答质量、性能、成本和安全五个维度。方案上做消融对比和容量压测。权衡上我们明确列出五对取舍，比如用混合检索的复杂度换召回鲁棒性，用分层和缓存控制实时性成本。")

# 12 局限、改进与分工
s = prs.slides.add_slide(BLANK)
slide_header(s, "十一、风险局限、改进与分工", 12)
add_text(s, 0.8, 1.5, 5.8, 0.5, [{"text": "局限与改进", "size": 16, "bold": True, "color": PRIMARY}])
add_text(s, 0.8, 2.05, 5.8, 4.0, [
    {"text": "· 原型仅用公开数据集小子集，本地哈希嵌入语义有限 → 换 bge-m3 真实嵌入", "size": 14, "space": 10},
    {"text": "· 图谱尚在设计阶段，抽取质量依赖校对 → 补全抽取与人工校验流程", "size": 14, "space": 10},
    {"text": "· 端到端延迟受推理与重排序影响 → 异步索引与结果缓存", "size": 14, "space": 10},
    {"text": "· 图谱维护成本过高时，可退化为仅核心术语建图", "size": 14, "space": 10},
])
add_text(s, 7.0, 1.5, 5.5, 0.5, [{"text": "小组分工（5 人）", "size": 16, "bold": True, "color": PRIMARY}])
add_text(s, 7.0, 2.05, 5.5, 4.0, [
    {"text": "· 成员 1：场景与需求（第 1、2 章）", "size": 14, "space": 10},
    {"text": "· 成员 2：系统架构与选型（第 3、5 章）", "size": 14, "space": 10},
    {"text": "· 成员 3：数据模型与存储（第 4 章模型部分）", "size": 14, "space": 10},
    {"text": "· 成员 4：知识图谱与图数据库（第 4 章图谱部分）", "size": 14, "space": 10},
    {"text": "· 成员 5：治理评估与路演（第 6、7 章及 PPT）", "size": 14, "space": 10},
])
add_rect(s, 0.8, 6.2, 11.9, 0.7, fill=LIGHT)
add_text(s, 0.8, 6.2, 11.9, 0.7, [{"text": "谢谢，请各位老师批评指正", "size": 18, "bold": True, "color": PRIMARY, "align": PP_ALIGN.CENTER}], anchor=MSO_ANCHOR.MIDDLE)
notes(s, "最后说明局限：原型数据量小、嵌入语义弱、图谱待建、延迟偏高，我们给出了对应的改进路径。分工上五人分别负责架构、需求、模型、图谱和治理评估。汇报结束，欢迎老师提问。")

prs.save(OUT)
print("saved:", OUT, "slides:", len(prs.slides._sldIdLst))
