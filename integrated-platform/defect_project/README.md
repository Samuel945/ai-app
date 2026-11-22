# 视觉缺陷检测 + Agent 一体化系统

> 视觉系统（Windows）+ Agent（WSL）+ 管理控制台，全部数据与代码位于 E 盘。

## 一键启动（推荐）

双击 **`start_all.bat`**，或命令行运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File E:\defect_project\start_all.ps1
```

脚本会自动完成：
1. 环境自检：Python venv / 依赖 / 模型权重 / WSL Node / Agent npm 依赖，缺失项自动安装
2. 启动视觉 Bridge（:8765）→ 管理控制台（:8080）→ WSL Agent（:8766）
3. 健康检查后自动打开浏览器 `http://127.0.0.1:8080`

## 组件与端口

| 组件 | 端口 | 启动方式 | 说明 |
|------|------|----------|------|
| 视觉检测 GUI | - | `python 11_gui_vision_app.py` 或控制台按钮 | tkinter 批量检测界面 |
| Vision Bridge | 8765 | `python vision_bridge_server.py` | 视觉结果 HTTP 服务 + 知识图谱 API（/kg/*）|
| 管理控制台 | 8080 | `python console_server.py` | Web 前端 + Agent 代理 + 看门狗 + WSL 心跳保活 |
| Agent 服务模式 | 8766 | `npm run serve`（WSL）| console-server.ts，供控制台远程调用 |
| Agent 交互模式 | - | `npm run dev`（WSL）| 原命令行交互模式，保持不变 |
| 知识图谱 | - | 随 Bridge 自启 | KuzuDB 图数据库，数据在 `kg_data/` |

## 控制台功能

- **总览**：三服务状态、最新运行统计、快捷打开视觉 GUI
- **运行记录**：批次列表、OK/NG 统计、图表放大、分析报告
- **Agent 对话**：直接向 Agent 提问（自动路由视觉/知识图谱插件）
- **知识图谱**：图数据库统计、力导向图可视化、自然语言查询、事实知识写入
- **环境与修复**：一键自检 + 缺失依赖自动安装

## 常用 API

```powershell
# Agent 提问
Invoke-RestMethod -Uri http://127.0.0.1:8080/api/agent/ask -Method Post `
  -Body '{"question":"请分析最近一次视觉运行结果"}' -ContentType 'application/json; charset=utf-8'

# 知识图谱查询
Invoke-RestMethod -Uri http://127.0.0.1:8080/api/kg/query -Method Post `
  -Body '{"question":"哪个ROI异常最严重"}' -ContentType 'application/json; charset=utf-8'

# 环境自检 / 修复
Invoke-RestMethod http://127.0.0.1:8080/api/system/env_check
Invoke-RestMethod http://127.0.0.1:8080/api/system/env_fix -Method Post
```

## 可靠性设计（2026-11-22 新增）

- **WSL 空闲关机对策**：WSL 空闲约 15 秒自动关机会杀掉 Agent。控制台内置 8 秒心跳线程防止关机；Agent 注册为 systemd 服务（`agent-console`），开机自启、崩溃 5 秒自动重启。
- **看门狗**：控制台每 25 秒检查 Agent；仅在 systemd 服务非 active 时才重启（避免把启动中误判为掉线）。
- **桥接地址自适应**：Agent 侧 `resolveVisionBridgeBaseUrl()` 自动探测 Windows 主机 IP（环境变量 → WSL 网关），换网络不断连。

## 文档

- Agent 功能拆解与扩展建议：`docs/agent功能拆解与扩展建议.md`
- 项目操作说明（原版）：`E:\vision+agent项目操作说明与展示.pdf`
