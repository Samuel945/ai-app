# 一体化整合平台（Vision + Agent + RAG）

本目录是 **2026-11-22 完成的三系统一体化整合版**，与仓库根目录下此前上传的三个独立项目目录（`defect_project/`、`kode-agent-sdk/`、`multimodal-rag-platform/`）**相互独立、互不影响**。旧目录保留为早期版本存档，本目录为当前完整可运行版本。

## 目录结构

```
integrated-platform/
├── defect_project/            视觉缺陷检测系统 + 管理控制台（Windows, Python）
├── kode-agent-sdk/            Agent 智能体（WSL Ubuntu, Node.js/TypeScript）
├── multimodal-rag-platform/   知识库 RAG 平台「知枢 KnowHub」（Windows, Python/FastAPI）
└── UPDATE-2026-11-22.md       本轮整合的改动清单
```

## 系统架构

```
                    ┌────────────────────────────┐
                    │   管理控制台 :8080          │
                    │  总览/运行记录/对话/图谱/   │
                    │  RAG/API管理/报告中心/环境  │
                    └──────┬──────┬──────┬───────┘
              代理 /api/*  │      │      │
        ┌─────────────────┘      │      └──────────────┐
        ▼                        ▼                     ▼
┌───────────────┐        ┌──────────────┐      ┌──────────────────┐
│ 视觉 Bridge   │        │ Agent :8766  │      │ RAG 知枢 :8000   │
│ :8765         │◄───────│ (WSL Ubuntu) │─────►│ FastAPI+LangChain│
│ + KG /kg/*    │  插件  │ 7 个插件     │ 插件 │ 混合检索+重排    │
│ (KuzuDB)      │        │ DeepSeek LLM │      │ + networkx KG    │
└───────────────┘        └──────────────┘      └──────────────────┘
```

- **视觉缺陷检测**（`defect_project/`）：YOLOv8-cls 对四耳位 ROI 做 OK/NG 判定，Bridge 服务封装 REST API，KuzuDB 知识图谱沉淀检测数据与事实知识。
- **Agent**（`kode-agent-sdk/`）：运行在 WSL，挂载 Vision / Knowledge-Graph / RAG 三个自研 HTTP 插件，可用自然语言同时调度三套系统。
- **RAG 知识库**（`multimodal-rag-platform/`）：BM25 + 向量（bge-small-zh-v1.5）混合检索 + CrossEncoder 重排 + DeepSeek 生成，含知识图谱与 OCR。

## 快速开始

### 0. 前置条件
- Windows 10/11 + Python 3.10+（建议 Miniconda）
- WSL2 + Ubuntu + Node.js 18+
- 一个 OpenAI 兼容的 LLM API Key（如 SiliconFlow / DeepSeek 官方）

### 1. 视觉系统 + 控制台（Windows）
```powershell
cd integrated-platform/defect_project
python -m pip install -r requirements.txt
copy .env.example .env        # 按需修改
python vision_bridge_server.py    # 窗口1：视觉 Bridge :8765
python console_server.py          # 窗口2：管理控制台 :8080
```
或直接双击 `start_all.bat`（自动检测环境并按 7 步启动全部服务，包括 RAG 与 WSL Agent）。

### 2. Agent（WSL Ubuntu）
```bash
cd ~/projects/kode-agent-sdk    # 把本目录 kode-agent-sdk/ 内容放到 WSL 的该路径
npm install
cp env.example .env             # 填入你的 DEEPSEEK_API_KEY / BASE_URL / MODEL
sudo bash install_agent_service.sh   # 安装 systemd 服务（脚本在 defect_project/ 下）
npm run serve                   # 或手动 node examples/console-server.ts
```
> Agent 通过 WSL 网关 IP 自动探测访问 Windows 侧服务（env → ip route → 默认候选），无需固定 IP。

### 3. RAG 知识库（Windows）
```powershell
cd integrated-platform/multimodal-rag-platform
python -m pip install -r requirements.txt
copy env.example .env           # 填入你的 LLM_API_KEY
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
浏览器访问 http://127.0.0.1:8000 即为自带问答面板；控制台 http://127.0.0.1:8080 的「知识库 RAG」页已内嵌该面板。

## 脱敏说明

- 所有 `.env` / API Key **均未上传**，仓库内只保留 `env.example` / `.env.example` 占位模板，拉取后自行填入自己的 Key。
- 运行数据全部不入库：检测图像批次（gui_runs）、知识图谱库（kg_data）、巡检/预警/反馈数据（reports、data）、向量库（.kode/chroma_rag）、上传文件、日志等均已排除。
- 重排模型 `bge-reranker-base` 体积较大未上传；`env.example` 中该配置默认注释即可跳过（引擎会自动降级），或自行从 HuggingFace 下载后放入 `.kode/models/bge-reranker-base`。
- YOLO 权重 `yolov8n-cls.pt` / `yolo26n.pt` 首次运行时可由 ultralytics 自动下载。

## 与旧目录的关系

| 仓库位置 | 内容 | 状态 |
| --- | --- | --- |
| `defect_project/`（根） | 早期视觉脚本版本 | 保留，仅作历史参考 |
| `kode-agent-sdk/`（根） | 早期 Agent 版本 | 保留，仅作历史参考 |
| `multimodal-rag-platform/`（根） | 早期 RAG 版本 | 保留，仅作历史参考 |
| **`integrated-platform/`** | **2026-11-22 一体化整合版** | **当前推荐使用** |

详细改动见 [UPDATE-2026-11-22.md](UPDATE-2026-11-22.md)。
