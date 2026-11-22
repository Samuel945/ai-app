# kode-agent-sdk 功能拆解与扩展建议

> 生成时间：2026-11-22　|　代码位置：`~/projects/kode-agent-sdk`（WSL）

## 一、现有功能拆解

### 1. 核心运行时（src/core）
| 模块 | 职责 | 说明 |
|------|------|------|
| runtime.ts | Agent 运行时入口 | 统一装配各 Manager |
| agents/orchestrator | 多智能体编排器 | Planner→Executor→输出 的多角色流水线 |
| tasks | 任务管理 | 任务创建/开始/完成/失败、持久化 tasks.json |
| subtasks | 子任务管理 | 从任务自动拆分子任务，并行执行 |
| context | 上下文管理 | 记录用户输入、提取 facts、活跃目标、近 8 轮上下文压缩 |
| memory | 长期记忆 | 从输入中识别「偏好/事实」并存 memory.json，注入 prompt |
| hooks | 事件审计 | session/task/workflow/plugin 等全链路事件落盘 hooks-audit.json |
| permissions | 权限系统 | read/write/execute/vision 分级，工具调用审计 |
| recovery | 失败恢复 | 上下文超长→compact；网络类错误→backoff 重试；断点续跑 |
| skills | 技能系统 | 扫描 .skills 目录、按关键词打分选技能、沙箱化加载 |
| plugins | 插件系统 | 内置 5+1 插件清单 + 外部 .kode/plugins.json，按意图选 top3 执行 |
| prompt | 提示词构建 | System Prompt 组装（context+memory+task+audit+skills+plugins） |

### 2. 工具层（src/tools）
- 文件：fs_read / fs_write / fs_edit / fs_multi_edit / fs_glob / fs_grep
- 终端：bash_run（后台执行+日志）、bash_logs、bash_kill
- 任务：task_run、todo_read / todo_write
- 扩展：mcp（MCP 协议工具）、skills（技能调用）、registry / toolkit（工具注册与类型推断）

### 3. 基础设施层（src/infra）
- 模型 Provider：Anthropic / OpenAI / Gemini（含重试、fork、usage 统计）；当前项目用 DeepSeek（OpenAI 兼容）
- 存储后端：JSON Store（当前）/ SQLite / Postgres（可切换）
- 沙箱：E2B、OpenSandbox（云端代码执行，当前未启用）

### 4. 项目内新增/桥接部分
- Vision HTTP Bridge 插件：读最新运行 /latest、/summary、/bundle、图表、/ask 分析
- Knowledge Graph HTTP Bridge 插件（本次新增）：查询 KuzuDB 知识图谱
- console-server.ts（本次新增）：无头 HTTP 服务模式（端口 8766），供管理控制台远程调用
- systemd 服务 agent-console：开机自启、崩溃自动重启、WSL 空闲不中断

## 二、可补充的模块建议（按优先级）

### P0（直接提升现有系统价值）
1. **RAG 检索模块（向量库）**：把历次运行的 agent_analysis_bundle / 人工报告做向量化（如 chromadb 或 sqlite-vss），Agent 回答「历史上 NG 率变化趋势」「上次同类问题怎么处理的」时直接检索。与知识图谱互补：图谱管关系，向量管语义。
2. **定时巡检任务（Scheduler）**：每日自动拉取最新运行→生成日报（NG 率、异常 ROI 排名、与昨日对比），可推送飞书/邮件。现 src/infra 只有被动响应，缺主动调度。
3. **多模态视觉问答**：现在 Agent 只看结构化 JSON，不看图。把 NG 图片通过视觉模型（如 GPT-4o/Qwen-VL）做图像级二次研判，输出「缺陷形态描述」，可显著提升根因分析质量。

### P1（工程化与可靠性）
4. **对话历史持久化与多会话**：当前 context 只保留 8 轮，且控制台无会话概念。增加 session_id 维度的持久化（已有 sqlite 后端可直接用）。
5. **工具白名单与审批工作台**：权限系统已分级，但无「待审批队列」。在管理控制台加审批页，Agent 执行敏感命令时推送到前端确认（对应 console-server 的 askYesNo 自动放行）。
6. **评测与回归（Eval）**：对「分析运行结果」这类高频任务建 10~20 个标准问答对，每次改 prompt/插件后跑回归，防止质量回退。
7. **运行预警规则引擎**：在视觉 Bridge 加阈值规则（如某 ROI NG 率>30% 或连续 3 批上升→触发 Agent 自动写分析并推送）。

### P2（能力扩展）
8. ** MCP 工具生态接入**：src/tools/mcp 已有基础，接 Filesystem MCP、数据库 MCP，让 Agent 直接查 MES/数据库。
9. **Web 搜索插件**：缺陷机理、行业标准（如 IPC-A-610）检索，辅助根因分析。
10. **子智能体协作（多 Agent）**：orchestrator 已有雏形，可拆「数据分析 Agent + 报告撰写 Agent + 质检复核 Agent」三角色互审，提高报告可靠性。
11. **报告导出**：一键把控制台分析结果导出为 PDF/Word 周报。
12. **用户反馈闭环**：控制台对 Agent 回答加 👍/👎，记录到 hooks 审计，作为后续优化的数据。

## 三、与本次新增模块的配合建议
- 知识图谱（KuzuDB）已支持 Fact 节点：建议把 RAG 检索命中的结论定期「蒸馏」成 Fact 写入图谱（控制台已提供 /api/kg/fact 接口）。
- 图谱后续可加节点：Agent（谁执行的）、Equipment（设备/治具）、Shift（班次），用于做「人机料法环」关联分析。
