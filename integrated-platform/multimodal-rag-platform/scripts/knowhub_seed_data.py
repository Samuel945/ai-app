# -*- coding: utf-8 -*-
"""
生成「知枢 KnowHub」演示知识库的真实文件：
- data/knowhub/docs 下的 md / txt / docx / xlsx 文档
- data/knowhub/kg/triples.json 知识图谱三元组
- data/knowhub/qa/seed_qa.jsonl 问答样例（含标准答案与关键词）

说明：文档内容为本课程作业演示自行编写的中文知识文本，场景为内部新员工知识手册；
公开基准数据集（DuReader、MS MARCO、DocVQA、ChartQA、CN-DBpedia、Wikidata）
作为评测与图谱参考，不在本地落盘全量数据。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from docx import Document
from openpyxl import Workbook

DOCS_DIR = ROOT_DIR / "data" / "knowhub" / "docs"
KG_DIR = ROOT_DIR / "data" / "knowhub" / "kg"
QA_DIR = ROOT_DIR / "data" / "knowhub" / "qa"

# ---------------------------------------------------------------------------
# 1. 文档正文
# ---------------------------------------------------------------------------

DOC_01 = """# 新人入职手册

## 入职流程
新员工入职第一天由人力资源部对接人引导完成报到。报到时需提交身份证件、学历证明与银行卡信息，签署劳动合同与保密协议。报到完成后，对接人带领熟悉办公环境、介绍团队成员，并发放门禁卡与办公设备。

入职第一周安排入职引导，包括公司组织架构介绍、信息安全基线培训、内部系统使用培训与团队见面会。新员工应在三天内完成统一身份认证账号的激活，并设置符合密码规范的初始密码。

## 账号开通
新员工的统一身份认证账号由信息技术部根据入职名单统一开通。账号开通后，员工使用工号与初始密码登录内部门户，首次登录须绑定多因素认证方式。账号权限按照岗位角色自动分配，默认仅开通办公邮箱、内部知识库与即时通讯工具。

若入职后发现缺少业务系统权限，员工需在权限申请单中填写系统名称、用途与预计使用期限，由直属主管审批后提交信息技术部开通。账号开通一般在一个工作日内完成，特殊系统需额外评估。

## 培训安排
入职两周内完成信息安全、数据分级与保密制度培训并通过测验。技术岗位还需完成代码规范、文档协作规范与研发流程培训。培训材料与录屏均收录在内部知识库，可按术语检索回看。

## 办公环境与支持
办公设备、网络与会议室预约由行政与信息技术部分别支持。遇到账号、网络或设备问题，先在知识库检索常见问题，仍无法解决时提交工单。知识库回答均附带来源文档，便于核对制度原文。
"""

DOC_02 = """# 账号与权限管理制度

## 账号申请
所有内部系统账号统一由统一身份认证平台管理。账号申请须基于岗位需要，遵循最小权限原则：员工仅获得完成本职工作所必需的系统与数据访问范围。申请流程为：员工提交权限申请单，直属主管确认业务必要性，信息技术部复核权限范围后开通。

外部合作人员账号须单独登记有效期，到期自动回收，不得与正式员工账号共用。

## 角色权限矩阵
系统按角色分配权限，常见角色包括普通员工、团队负责人、知识管理员与系统管理员。普通员工可阅读授权范围内的文档并提交问答；团队负责人可审批本团队权限申请；知识管理员负责文档入库、元数据维护与过期内容下线；系统管理员负责账号、角色与审计配置。

文档级权限在入库时标注密级与可见部门，检索时先按用户权限过滤候选文档，避免越权片段进入问答上下文。

## 密码与多因素认证
密码长度不少于十二位，须包含大小写字母、数字与符号，不得使用生日、工号等易猜组合。统一身份认证账号必须绑定多因素认证，连续多次登录失败将临时锁定。密码每九十天更换一次，历史密码不得重复使用。

## 离职权限回收
员工离职当日，人力资源部在系统中提交离职状态，信息技术部自动回收其全部系统账号与文档访问权限，保留必要的审计记录。离职人员名下文档与未完成任务须在离职交接清单中明确接手人。

## 数据分级
内部数据分为公开、内部、敏感三级。敏感文档入库时标注敏感标签，问答与检索过程对敏感字段做脱敏处理；未经审批不得将内部数据发送至外部模型或个人存储。
"""

DOC_03 = """# 项目文档协作规范

## 文档命名与目录
项目文档统一存放在知识库对应项目目录下，命名格式为「项目名-文档类型-版本号」。文档类型包括需求说明、设计方案、会议纪要、操作手册与复盘记录。目录按项目、阶段与文档类型分层存放，零散个人笔记不进入正式知识库。

## 版本管理
文档采用语义化版本号：主版本号在内容结构或结论发生重大变化时递增，次版本号在补充说明或修订措辞时递增。每次更新记录修改人、修改时间与变更摘要。被新版本接替的旧版本保留在历史版本中，通过接替关系关联，不直接删除。

## 评审流程
设计方案与制度类文档在入库前须经过评审：作者提交评审稿，指定评审人检查内容准确性、术语一致性与权限标注，评审通过后发布。会议纪要在会后两个工作日内整理入库，并关联对应项目与决策事项。

## 归档与下线
项目结项后，相关文档转入归档目录。超过有效期、被新制度替代或失去业务价值的文档，由知识管理员标记下线；下线文档保留元数据与血缘记录，便于追溯历史问答出处。
"""

DOC_04 = """常见问题解答

问：忘记统一身份认证密码怎么办？
答：在内部门户登录页点击“忘记密码”，通过绑定的手机或邮箱验证后重置；若验证方式失效，联系信息技术部工单处理。重置后须重新绑定多因素认证。

问：权限申请一般需要多久？
答：普通系统权限在一个工作日内开通；涉及敏感数据或特殊业务系统的权限，需经过主管与数据 Owner 审批，通常三到五个工作日。

问：找不到需要的制度文档怎么办？
答：先在知识库用关键词或自然语言提问检索，问答结果会附带来源文档；仍找不到时联系知识管理员补充入库，或在意见反馈中登记缺失主题。

问：文档里的术语在哪里查定义？
答：知识库的术语对照表收录常用术语的中英文名称、定义与所属类别，可按术语名检索；术语与相关制度文档通过知识图谱互相关联。

问：离职后还能访问内部文档吗？
答：不能。离职当日账号与文档权限自动回收，仅保留审计记录；工作交接须在离职前完成。

问：上传的图片或截图能被检索到吗？
答：可以。流程截图与扫描件经 OCR 转为文本后入库，文本与图像来源都会记录在元数据中，问答时可回溯到原始文件。
"""

DOC_05_DOCX = {
    "title": "部门与职责说明",
    "paragraphs": [
        "本文档说明知识库相关部门的职责分工与对接人，用于跨部门协作与问题定位。",
        "人力资源部负责入职与离职流程、培训安排与人员状态维护，对接人为张敏。",
        "信息技术部负责统一身份认证、账号权限、系统运维与知识库平台技术保障，对接人为李伟。",
        "知识管理小组负责文档入库规范、术语维护、内容质量巡检与过期下线，对接人为王芳。",
        "各部门指定一名文档联络人，负责本部门文档的提交、更新与权限确认。",
    ],
    "table": [
        ["部门", "主要职责", "对接人", "负责文档"],
        ["人力资源部", "入职离职、培训安排、人员状态", "张敏", "新人入职手册"],
        ["信息技术部", "账号权限、系统运维、平台技术保障", "李伟", "账号与权限管理制度"],
        ["知识管理小组", "入库规范、术语维护、质量巡检", "王芳", "项目文档协作规范"],
    ],
}

DOC_06_XLSX = {
    "title": "术语对照表",
    "headers": ["术语", "英文", "定义", "所属类别"],
    "rows": [
        ["统一身份认证", "Single Sign-On / SSO", "用一套账号密码与多因素认证访问多个内部系统的认证机制", "权限与账号"],
        ["角色权限", "Role-based Access Control", "按岗位角色分配系统与文档访问范围的权限模型", "权限与账号"],
        ["向量检索", "Vector Retrieval", "把文本转为稠密向量，按语义相似度召回相关片段的检索方式", "检索技术"],
        ["BM25", "BM25", "基于词项频率与逆文档频率的关键词稀疏检索算法", "检索技术"],
        ["重排序", "Rerank", "对初筛候选片段用交叉编码器重新打分排序的环节", "检索技术"],
        ["知识图谱", "Knowledge Graph", "以实体为节点、关系为边组织的结构化语义网络", "知识组织"],
        ["三元组", "Triple", "由头实体、关系、尾实体组成的基本知识表示单元", "知识组织"],
        ["混合检索", "Hybrid Retrieval", "融合关键词检索、向量检索与重排序的召回路线", "检索技术"],
    ],
}

DOC_07 = """# RAG 知识平台手册

## 检索增强生成
检索增强生成（RAG）在大模型生成回答之前，先从内部知识库检索相关片段，把片段作为上下文交给模型，再生成带出处的回答。它缓解了大模型知识过时、无法溯源与越权使用的问题，适合企业内部知识问答场景。

## 向量检索
向量检索把文档片段与查询文本编码为稠密向量，通过余弦相似度衡量语义接近程度，能够匹配同义表述与口语化提问。嵌入模型决定向量质量，本平台规划使用多语言长文本嵌入模型，原型阶段使用本地哈希嵌入兜底。

## BM25 关键词检索
BM25 是基于词项频率与逆文档频率的稀疏检索算法，擅长术语、编号、专有名词等精确命中。中文查询先经分词再计算相关性。向量检索与 BM25 互补：前者覆盖语义近似，后者保证关键词精确。

## 重排序
初筛召回的候选片段由交叉编码器重排序模型逐对打分，按相关性重新排列。重排序在混合召回之后进行，权重高于初筛分数，用于把最相关的片段排到前面。

## 混合检索
混合检索并行发起 BM25 稀疏召回与向量稠密召回，融合去重后交给重排序模型，再结合知识图谱的实体邻居扩展补充跨文档关联。检索结果附带来源文档、片段编号与分数，便于溯源。

## 知识图谱与三元组
知识图谱以实体为节点、关系为边组织知识，基本单元是三元组（头实体，关系，尾实体）。节点类型包括文档、章节、术语、部门、责任人与版本；关系包括包含、定义、引用、负责、接替与相关联。图谱弥补向量检索缺乏全局实体与版本关联的不足，支持多跳遍历，例如沿术语—章节—文档—部门边查询某个术语由哪个部门负责、在新旧版本间有何变化。
"""

# ---------------------------------------------------------------------------
# 2. 知识图谱三元组
# ---------------------------------------------------------------------------

KG_NODES = [
    {"id": "D01", "type": "Document", "props": {"name": "新人入职手册", "version": "V2.0", "dept": "人力资源部", "aliases": ["入职手册", "新员工", "入职流程", "培训安排"]}},
    {"id": "D02", "type": "Document", "props": {"name": "账号与权限管理制度", "version": "V2.0", "dept": "信息技术部", "aliases": ["权限制度", "账号权限", "账号与权限", "权限管理"]}},
    {"id": "D03", "type": "Document", "props": {"name": "项目文档协作规范", "version": "V1.0", "dept": "知识管理小组", "aliases": ["文档协作", "协作规范", "版本管理"]}},
    {"id": "D04", "type": "Document", "props": {"name": "常见问题解答", "version": "V1.0", "dept": "知识管理小组", "aliases": ["FAQ", "问题解答", "常见问题"]}},
    {"id": "D05", "type": "Document", "props": {"name": "部门与职责说明", "version": "V1.0", "dept": "人力资源部", "aliases": ["部门职责", "职责说明", "分工"]}},
    {"id": "D06", "type": "Document", "props": {"name": "术语对照表", "version": "V1.0", "dept": "知识管理小组", "aliases": ["术语表", "术语", "定义对照"]}},
    {"id": "D07", "type": "Document", "props": {"name": "RAG知识平台手册", "version": "V1.0", "dept": "信息技术部", "aliases": ["RAG手册", "平台手册", "检索技术"]}},
    {"id": "T_SSO", "type": "Term", "props": {"name": "统一身份认证", "aliases": ["SSO", "单点登录", "账号", "密码", "登录", "账号密码", "忘记密码"]}},
    {"id": "T_ROLE", "type": "Term", "props": {"name": "角色权限", "aliases": ["RBAC", "权限", "权限申请", "访问权限", "角色权限矩阵"]}},
    {"id": "T_VER", "type": "Term", "props": {"name": "文档版本", "aliases": ["版本号", "版本"]}},
    {"id": "T_VEC", "type": "Term", "props": {"name": "向量检索", "aliases": ["向量召回", "向量"]}},
    {"id": "T_BM25", "type": "Term", "props": {"name": "BM25", "aliases": ["关键词检索", "关键词", "稀疏检索"]}},
    {"id": "T_RER", "type": "Term", "props": {"name": "重排序", "aliases": ["rerank", "重排", "排序"]}},
    {"id": "T_KG", "type": "Term", "props": {"name": "知识图谱", "aliases": ["KG", "图谱"]}},
    {"id": "T_TRIP", "type": "Term", "props": {"name": "三元组", "aliases": ["triple"]}},
    {"id": "T_HYB", "type": "Term", "props": {"name": "混合检索", "aliases": ["混合召回", "混合", "融合检索"]}},
    {"id": "DEP_HR", "type": "Department", "props": {"name": "人力资源部", "aliases": ["人力", "人事"]}},
    {"id": "DEP_IT", "type": "Department", "props": {"name": "信息技术部", "aliases": ["IT部", "信息技术", "信息部"]}},
    {"id": "DEP_KM", "type": "Department", "props": {"name": "知识管理小组", "aliases": ["知识管理"]}},
    {"id": "P_ZHANG", "type": "Person", "props": {"name": "张敏", "role": "HR 对接人"}},
    {"id": "P_LI", "type": "Person", "props": {"name": "李伟", "role": "IT 对接人"}},
    {"id": "P_WANG", "type": "Person", "props": {"name": "王芳", "role": "知识管理对接人"}},
]

KG_EDGES = [
    {"source": "D01", "relation": "CONTAINS", "target": "T_SSO", "props": {"section": "账号开通"}},
    {"source": "D01", "relation": "DEFINES", "target": "T_SSO", "props": {}},
    {"source": "D02", "relation": "DEFINES", "target": "T_ROLE", "props": {}},
    {"source": "D02", "relation": "DEFINES", "target": "T_SSO", "props": {}},
    {"source": "D03", "relation": "DEFINES", "target": "T_VER", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_VEC", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_BM25", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_RER", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_KG", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_TRIP", "props": {}},
    {"source": "D07", "relation": "DEFINES", "target": "T_HYB", "props": {}},
    {"source": "DEP_IT", "relation": "RESPONSIBLE_FOR", "target": "D02", "props": {}},
    {"source": "DEP_HR", "relation": "RESPONSIBLE_FOR", "target": "D01", "props": {}},
    {"source": "DEP_KM", "relation": "RESPONSIBLE_FOR", "target": "D03", "props": {}},
    {"source": "DEP_KM", "relation": "RESPONSIBLE_FOR", "target": "D06", "props": {}},
    {"source": "DEP_HR", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "DEP_IT", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "DEP_KM", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "P_ZHANG", "relation": "MEMBER_OF", "target": "DEP_HR", "props": {}},
    {"source": "P_LI", "relation": "MEMBER_OF", "target": "DEP_IT", "props": {}},
    {"source": "P_WANG", "relation": "MEMBER_OF", "target": "DEP_KM", "props": {}},
    {"source": "P_ZHANG", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "P_LI", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "P_WANG", "relation": "RESPONSIBLE_FOR", "target": "D05", "props": {}},
    {"source": "D04", "relation": "CONTAINS", "target": "T_SSO", "props": {"section": "常见问题"}},
    {"source": "D04", "relation": "CONTAINS", "target": "T_ROLE", "props": {"section": "常见问题"}},
    {"source": "D02", "relation": "SUPERSEDES", "target": "D02", "props": {"note": "V2.0 接替 V1.0"}},
    {"source": "T_SSO", "relation": "RELATED_TO", "target": "T_ROLE", "props": {}},
    {"source": "T_VEC", "relation": "RELATED_TO", "target": "T_HYB", "props": {}},
    {"source": "T_BM25", "relation": "RELATED_TO", "target": "T_HYB", "props": {}},
    {"source": "T_RER", "relation": "RELATED_TO", "target": "T_HYB", "props": {}},
    {"source": "T_KG", "relation": "RELATED_TO", "target": "T_TRIP", "props": {}},
]

# ---------------------------------------------------------------------------
# 3. 问答样例
# ---------------------------------------------------------------------------

SEED_QA = [
    {"id": "q01", "question": "统一身份认证是什么，在哪份制度里", "reference_answer": "统一身份认证是用一套账号与多因素认证访问多个内部系统的机制，入职手册与账号权限制度中均有说明。", "gold_sources": ["01_新人入职手册.md", "02_账号与权限管理制度.md"], "expected_keywords": ["统一身份认证", "账号"], "top_k": 5},
    {"id": "q02", "question": "账号权限申请的流程是什么", "reference_answer": "员工提交权限申请单，直属主管确认必要性，信息技术部复核后开通，遵循最小权限原则。", "gold_sources": ["02_账号与权限管理制度.md"], "expected_keywords": ["权限", "申请", "主管"], "top_k": 5},
    {"id": "q03", "question": "员工离职后权限如何处理", "reference_answer": "离职当日提交离职状态，系统自动回收账号与文档权限，保留审计记录，文档交接须明确接手人。", "gold_sources": ["02_账号与权限管理制度.md"], "expected_keywords": ["离职", "回收", "审计"], "top_k": 5},
    {"id": "q04", "question": "文档版本号是怎么管理的", "reference_answer": "文档采用语义化版本号，重大变化递增主版本，补充修订递增次版本，更新记录修改人与变更摘要，旧版本通过接替关系保留。", "gold_sources": ["03_项目文档协作规范.md"], "expected_keywords": ["版本", "评审", "变更"], "top_k": 5},
    {"id": "q05", "question": "忘记密码应该怎么办", "reference_answer": "在登录页通过手机或邮箱验证后重置，验证方式失效则提交信息技术部工单，重置后重新绑定多因素认证。", "gold_sources": ["04_常见问题解答.txt"], "expected_keywords": ["密码", "重置", "工单"], "top_k": 5},
    {"id": "q06", "question": "哪个部门负责账号与权限制度", "reference_answer": "账号与权限管理制度由信息技术部负责，对接人为李伟。", "gold_sources": ["05_部门与职责说明.docx", "02_账号与权限管理制度.md"], "expected_keywords": ["信息技术部", "李伟"], "top_k": 5},
    {"id": "q07", "question": "向量检索是什么原理", "reference_answer": "向量检索把文本编码为稠密向量，按余弦相似度衡量语义接近程度，擅长匹配同义表述与口语化提问。", "gold_sources": ["07_RAG知识平台手册.md"], "expected_keywords": ["向量", "语义", "相似度"], "top_k": 5},
    {"id": "q08", "question": "BM25 是哪种检索方式", "reference_answer": "BM25 是基于词项频率与逆文档频率的关键词稀疏检索算法，擅长术语、编号与专有名词精确命中。", "gold_sources": ["07_RAG知识平台手册.md"], "expected_keywords": ["BM25", "关键词", "词项"], "top_k": 5},
    {"id": "q09", "question": "什么是知识图谱和三元组", "reference_answer": "知识图谱以实体为节点、关系为边组织知识，基本单元是头实体、关系、尾实体组成的三元组。", "gold_sources": ["07_RAG知识平台手册.md"], "expected_keywords": ["知识图谱", "三元组", "实体"], "top_k": 5},
    {"id": "q10", "question": "混合检索结合了哪些环节", "reference_answer": "混合检索并行 BM25 与向量召回，融合去重后由重排序模型打分，并结合知识图谱实体邻居扩展。", "gold_sources": ["07_RAG知识平台手册.md"], "expected_keywords": ["BM25", "向量", "重排序"], "top_k": 5},
    {"id": "q11", "question": "新入职员工有哪些培训安排", "reference_answer": "入职两周内完成信息安全、数据分级与保密培训并通过测验，技术岗位还需完成代码规范、文档协作与研发流程培训。", "gold_sources": ["01_新人入职手册.md"], "expected_keywords": ["培训", "信息安全", "测验"], "top_k": 5},
    {"id": "q12", "question": "术语定义在哪里查", "reference_answer": "术语对照表收录常用术语的中英文名称、定义与类别，可按术语名检索，并与相关制度文档通过图谱关联。", "gold_sources": ["06_术语对照表.xlsx"], "expected_keywords": ["术语", "定义"], "top_k": 5},
]


def write_text_files():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "01_新人入职手册.md").write_text(DOC_01, encoding="utf-8")
    (DOCS_DIR / "02_账号与权限管理制度.md").write_text(DOC_02, encoding="utf-8")
    (DOCS_DIR / "03_项目文档协作规范.md").write_text(DOC_03, encoding="utf-8")
    (DOCS_DIR / "04_常见问题解答.txt").write_text(DOC_04, encoding="utf-8")
    (DOCS_DIR / "07_RAG知识平台手册.md").write_text(DOC_07, encoding="utf-8")


def write_docx():
    doc = Document()
    doc.add_heading(DOC_05_DOCX["title"], level=1)
    for para in DOC_05_DOCX["paragraphs"]:
        doc.add_paragraph(para)
    table = doc.add_table(rows=len(DOC_05_DOCX["table"]), cols=4)
    table.style = "Table Grid"
    for r, row in enumerate(DOC_05_DOCX["table"]):
        for c, val in enumerate(row):
            table.cell(r, c).text = val
    doc.save(DOCS_DIR / "05_部门与职责说明.docx")


def write_xlsx():
    wb = Workbook()
    ws = wb.active
    ws.title = "术语对照表"
    ws.append(DOC_06_XLSX["headers"])
    for row in DOC_06_XLSX["rows"]:
        ws.append(row)
    wb.save(DOCS_DIR / "06_术语对照表.xlsx")


def write_kg():
    KG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"nodes": KG_NODES, "edges": KG_EDGES}
    (KG_DIR / "triples.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def write_qa():
    QA_DIR.mkdir(parents=True, exist_ok=True)
    with open(QA_DIR / "seed_qa.jsonl", "w", encoding="utf-8") as f:
        for item in SEED_QA:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def main():
    write_text_files()
    write_docx()
    write_xlsx()
    write_kg()
    write_qa()
    docs = sorted(p.name for p in DOCS_DIR.iterdir())
    print("文档文件:")
    for d in docs:
        print("  -", d)
    print(f"三元组节点: {len(KG_NODES)}，边: {len(KG_EDGES)}")
    print(f"问答样例: {len(SEED_QA)}")
    print("种子数据生成完成 ->", (ROOT_DIR / "data" / "knowhub"))


if __name__ == "__main__":
    main()
