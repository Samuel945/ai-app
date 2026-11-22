# 知枢 KnowHub 多模态 RAG + 知识图谱原型

面向内部团队制度 / 手册 / 项目文档的语义问答原型：文档解析入库 → 混合检索（BM25 + 向量 + 重排序）→ 知识图谱实体关联扩展 → 带出处的回答与溯源。本仓库基于原有 FastAPI + LangChain 骨架实现，可本地启动并在浏览器面板演示问答、检索结果与图谱关联。

## 一、功能一览

- 多类型文档入库：Markdown / TXT / DOCX / XLSX / PDF / 图片 OCR（图片 OCR 为可选兜底链路）
- 混合检索：BM25 关键词召回 + 向量稠密召回 + CrossEncoder 重排序，融合打分后返回 Top-K 片段
- 知识图谱：networkx 属性图，节点（Document / Term / Department / Person 等）与关系（CONTAINS / DEFINES / REFERENCES / RESPONSIBLE_FOR / SUPERSEDES / RELATED_TO / MEMBER_OF）落盘为 JSON，支持实体识别、一阶 / 多跳邻居查询与关联文档回溯
- 问答溯源：回答附带来源文件、片段编号与各项检索分数；检索时自动识别问题中的图谱实体并补充关联信息
- 离线回退：未配置或调用 LLM 失败时，自动降级为抽取式回答，服务不中断
- 批量评测：在种子问答集上统计 Hit@1/3/5、MRR@5、关键词覆盖率与图谱实体命中

## 二、目录结构

```
multimodal-rag-platform/
├─ app/
│  ├─ main.py                      # FastAPI 入口，挂载 rag_api
│  ├─ api/rag_api.py                # Web 面板与 HTTP 接口
│  ├─ services/
│  │  ├─ rag/langchain_rag.py       # RAG 引擎：混合检索 + 重排 + LLM/离线回退 + 图谱接入
│  │  ├─ rag/file_ingest.py         # 多格式文本抽取
│  │  ├─ chunking/text_chunker.py    # 切块
│  │  └─ kg/kg_store.py             # 知识图谱存储与多跳查询（networkx）
│  └─ schemas/                      # 数据模型
├─ data/
│  ├─ knowhub/
│  │  ├─ docs/                      # 种子语料（md/txt/docx/xlsx，7 份真实文件）
│  │  ├─ kg/triples.json            # 图谱节点与三元组落盘文件
│  │  └─ qa/seed_qa.jsonl           # 演示问答样例（标准答案 + 关键词 + 出处）
│  └─ chunks/chunks.jsonl           # 由构建脚本回写的切块与清单
├─ scripts/
│  ├─ knowhub_seed_data.py          # 生成种子语料、三元组与问答样例
│  ├─ knowhub_build.py              # 清空旧库 → 解析切块 → 入库 → 回写清单
│  ├─ knowhub_demo.py                # 进程内演示与批量评测
│  └─ check_fallback.py              # 离线抽取式回退自检
├─ eval_reports/knowhub_demo/       # 评测报告（summary.json / detail.csv / report.md）
├─ .kode/models/                    # 本地重排模型 bge-reranker-base
├─ .env                             # 本地配置（含 LLM Key，勿外泄）
└─ requirements.txt
```

## 三、环境准备

已附带 `.venv` 可直接使用；若在新机器上重建：

```powershell
cd E:\projects\multimodal-rag-platform
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

配置项见 `.env`（可参照 `env.example`）：

- `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`：可选。留空或调用失败时自动走离线抽取式回答。
- `RERANKER_MODEL`：本地重排模型路径，默认 `.kode/models/bge-reranker-base`。
- `RAG_DB_DIR`：向量库与切块缓存目录，默认 `.kode/chroma_rag`。
- `KG_TRIPLES_PATH`：图谱三元组文件，默认 `data/knowhub/kg/triples.json`。

## 四、Windows 一键启动

双击项目根目录的 `一键启动.bat` 即可打开“知枢 KnowHub 启动中心”。

启动中心会自动完成以下工作：

- 检测 Python 3.10+，缺少 Python 时自动安装并创建 `.venv`
- 检查 `requirements.txt` 中的运行依赖，缺少包时自动执行 `pip install`
- 检查向量库与切块缓存，索引缺失时自动构建
- 启动 FastAPI 服务、等待模型加载并打开问答面板
- 检测端口占用，8000 被其他程序使用时自动切换到后续可用端口
- 在“API 配置”页保存、测试和快速切换 Base URL / API Key / 模型

常用 API 配置保存在 `.kode/launcher_profiles.json`，当前生效配置写入 `.env`。服务运行期间切换配置会调用本机热重载接口，无需重启整个检索服务。

## 五、快速开始（三步）

```powershell
# 1.（可选）重新生成种子语料、三元组与问答样例；仓库内已生成，可跳过
.venv\Scripts\python.exe scripts\knowhub_seed_data.py

# 2. 构建索引：重置旧向量库，解析 data/knowhub/docs 全部文档并入库
.venv\Scripts\python.exe scripts\knowhub_build.py

# 3. 启动 Web 服务
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 <http://127.0.0.1:8000> 即可看到问答面板，输入问题后可查看最终答案、检索结果（含分数）、知识图谱关联与上下文出处。

## 六、命令行演示与评测

```powershell
# 跑全部种子问答，输出评测报告到 eval_reports/knowhub_demo/
.venv\Scripts\python.exe scripts\knowhub_demo.py

# 只跑前 N 条
.venv\Scripts\python.exe scripts\knowhub_demo.py --limit 3

# 单条问题演示（进程内直接调用引擎）
.venv\Scripts\python.exe scripts\knowhub_demo.py --query "BM25 是什么"

# 离线回退自检：强制关闭 LLM，验证抽取式回答不报错
.venv\Scripts\python.exe scripts\check_fallback.py
```

## 七、HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 问答面板页面 |
| GET | `/health` | 服务与引擎状态（向量数、BM25、重排、LLM、图谱统计） |
| POST | `/rag/ask` | 问答，请求体 `{"query": "...", "top_k": 5, "show_context": true}` |
| POST | `/rag/upload` | 上传文件并入库（多选） |
| POST | `/rag/ask_with_files` | 先上传入库再问答（表单字段） |
| POST | `/rag/clear` | 清空知识库与上传缓存 |
| POST | `/admin/llm/reload` | 本机启动中心热重载 `.env` 中的 LLM 配置 |
| GET | `/kg/stats` | 图谱节点 / 边统计与完整导出 |
| GET | `/kg/query?entity=BM25&hops=1` | 按名称 / 别名查询实体与多跳邻居、关联文档 |

问答返回中 `kg` 字段包含识别到的实体、图谱关联文本与邻居明细；`answer_mode` 为 `llm_generated`（大模型生成）或 `offline_extractive`（离线抽取式）。

## 八、知识图谱设计

- 节点类型：`Document`（文档）、`Term`（术语）、`Department`（部门）、`Person`（责任人）、`Version`（版本）。
- 关系类型：`CONTAINS`（包含章节）、`DEFINES`（定义术语）、`REFERENCES`（引用）、`RESPONSIBLE_FOR`（负责）、`SUPERSEDES`（版本接替）、`RELATED_TO`（相关联）、`MEMBER_OF`（隶属）。
- 三元组落盘格式：`data/knowhub/kg/triples.json`，含 `nodes`（id / type / props）与 `edges`（source / relation / target / props）。
- 检索接入（图谱增强召回）：
  1. 问题文本按名称 / 别名做长词优先匹配，识别图谱实体；
  2. 沿多跳（hops=2）遍历实体邻居与关联文档，关系串拼入大模型上下文；
  3. 混合检索未覆盖到的图谱关联文档片段，以「图谱补全」标记补进召回候选列表；
  4. 面板「知识图谱关联」分区展示命中实体、关系邻居与图谱关联文档，检索卡片中标注「图谱补全」来源。

## 九、本次演示评测结果

基于 `data/knowhub/qa/seed_qa.jsonl` 12 条种子问题（进程内调用引擎，详见 `eval_reports/knowhub_demo/report.md`）：

| 指标 | 数值 |
|---|---:|
| 样本数 | 12 |
| Hit@1 | 0.8333 |
| Hit@3 | 1.0000 |
| Hit@5 | 1.0000 |
| MRR@5 | 0.9028 |
| 平均关键词覆盖率 | 0.9722 |
| 大模型生成 / 离线抽取 | 12 / 0 |
| 图谱实体命中问题数 | 6 / 12 |

> 说明：该结果仅反映本演示种子语料上的检索与回答表现，不作为对外基准结论。平均响应时间受外部 LLM 与本地重排模型影响，首次加载模型耗时较长。

## 十、公开数据集参考

种子语料为本课程作业演示自行编写的中文内部手册文本；公开基准数据集用于检索 / 多模态 / 图谱方向的评测对照，未在本地落盘全量数据：

- DuReader：中文真实搜索问答数据集（百度）
- MS MARCO Passage Ranking：英文段落检索基准
- DocVQA：文档图像问答（含 OCR）
- ChartQA：图表问答
- CN-DBpedia / Wikidata：中文与通用百科三元组，用于图谱构建参考

## 十一、注意事项

- 首次启动会加载本地重排模型（约 1.1 GB），等待数十秒属正常现象；之后请求复用已加载模型。
- 向量嵌入当前使用本地哈希嵌入兜底，保证离线可跑；如需更高语义召回，可在 `.env` 切换为本地 / 远端嵌入模型。
- 若启动时报 `WinError 10048 / 通常每个套接字地址只允许使用一次`，说明 8000 端口被其他程序占用：先确认占用进程（`Get-NetTCPConnection -LocalPort 8000 -State Listen` 查 PID，再 `Get-Process -Id <PID>`）；要么关闭占用程序后重启本项目，要么换端口启动：
  ```powershell
  .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
  ```
  然后浏览器打开 http://127.0.0.1:8001 。
- `.env` 中的 LLM Key 为本地敏感信息，请勿提交到公开仓库或写入交付文档。
- `.kode/launcher_profiles.json` 同样包含已保存的 API Key，请勿公开分享。
- 清空知识库（`/rag/clear` 或 `knowhub_build.py` 默认重置）后，需重新执行构建脚本入库。
