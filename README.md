# 此仓库存放个人的AI应用开发项目

## 项目概览

本仓库包含两个核心项目：

### 1. 基于 AI Agent 的缺陷检测视觉系统
围绕工业缺陷检测场景，搭建了一个支持 **任务分发 - 工具执行 - 结果聚合 - 智能分析** 的 AI Agent 系统。  
系统通过本地 HTTP Bridge 读取视觉推理结果，完成结构化分析、图表输出和异常点总结。

### 2. 多模态 RAG 知识检索与方案生成系统
构建支持 **OCR、多文档解析、混合检索、重排、知识问答** 的多模态 RAG 平台。  
支持 PDF / TXT / 图片等多种输入形式，适合知识检索、文档问答和方案生成类场景。

# 项目一：基于 AI Agent 的缺陷检测视觉系统

## 项目简介

这是一个面向工业外观缺陷检测的 AI Agent 系统。  
系统参考 Claude Code 的工作流设计，基于 Query Loop + Harness 架构搭建 Agent，并通过本地 HTTP Bridge 对接视觉推理结果，形成一个完整的闭环：

**任务分发 → 工具执行 → 结果聚合 → 智能分析**

该系统不仅能自动拉取视觉运行结果，还能进行结构化分析、生成图表、输出异常结论，并支持多种恢复策略与上下文管理。

## 核心功能

- 自动读取最新视觉运行结果
- 支持视觉结果结构化分析
- 输出异常耳朵、置信度、原因等信息
- 自动生成分析报告与图表
- 支持任务拆分与子任务并发执行
- 支持 Hook 审计、Memory、Context 管理
- 支持 compact / backoff / continue / fail 恢复策略
- 支持 filesystem / shell / vision-http 三类插件调用

## 项目展示
## AI Agent 视觉系统

![AI Agent 视觉系统演示](docs/ok.jpg)
*图：OK产品图*


![Vision Demo 1](docs/1.png)
*图：视觉系统GUI图*


![Vision Demo 2](docs/2.png)
*图：agent启动图*


![Vision Demo 3](docs/3.png)
*图：agent响应图*

![Vision Demo 4](docs/4.png)
*图：agent响应图*

# 项目二：多模态 RAG 知识检索与方案生成系统

## 项目简介

这是一个支持多种文档输入形式的多模态 RAG 平台，打通了：

**文件上传 → 内容抽取 → 知识入库 → 混合检索 → 重排 → 答案生成**

项目支持 PDF、TXT、图片等类型文档，结合 OCR 与混合召回策略，提高了知识检索的准确性和可用性。

## 核心功能

- 支持 PDF / TXT / 图片等多类型解析
- OCR 抽取图片文本并统一入库
- 支持知识问答与文档检索
- 支持 BM25 + 向量召回 + Rerank 混合检索
- 支持检索结果和分数可视化
- 支持索引持久化
- 支持异常降级与重启恢复
- 提供可复用的评测流程与结果报告

## 项目展示
![RAG Demo](docs/5.png)
*图：RAG登录页面图*

![RAG Demo](docs/6.png)
*图：RAG响应页面图*

## 项目成果摘要
### AI Agent 视觉系统
- 累计处理 348 张工业图片
- 完成 4 次 run 分析
- 输出 12 张图表
- 带标签评测下 Accuracy / Precision / Recall / F1 均为 100%
- 支持自动拉取视觉结果、结构化分析和结论输出
### 多模态 RAG 系统
- 支持 PDF / TXT / 图片多模态解析
- 完成自动化评测，系统成功率 100%
- Hit@5 = 82.00%
- MRR@5 = 0.683
- 平均关键词覆盖率 61.23%
- 支持稳定检索与问答输出

## 说明
- 本仓库主要用于展示个人在 AI 应用开发、Agent、RAG、计算机视觉工程化 方向的实践能力
- 仓库附有两个项目的操作流程与展示pdf文件
- 项目中部分路径、权重文件和数据集为本地开发环境配置，已做脱敏处理
- 项目参考learn-claude-code架构设计，链接：https://github.com/shareAI-lab/learn-claude-code/tree/main
- 基于kode-agent-sdk构建agent, 链接：https://github.com/shareAI-lab/Kode-agent-sdk
- 本仓库仅用于个人作品集展示与学习交流

# 项目三：三系统一体化整合平台（2026-11-22 新增）

## 简介

在上述两个项目基础上完成的**一体化整合版**：视觉缺陷检测系统 + Agent 智能体 + 知识库 RAG 平台三套系统打通，新增统一管理控制台与运维模块，完整收录在 **`integrated-platform/`** 目录（与本仓库此前的三个独立项目目录相互独立）。

- 视觉检测数据（KuzuDB 知识图谱）、Agent（DeepSeek，7 插件）、RAG（BM25+向量混合检索+重排）通过 HTTP 插件互相调用
- 新增管理控制台（:8080）：八个页面统一管理全部服务，含 API 管理（在线更换 LLM URL/Key/模型）、巡检日报、预警规则、反馈闭环、报告导出
- 双层服务保活：WSL 心跳 + 看门狗，实测无人值守稳定运行
- 一键启动：`start_all.bat` 七步自动拉起全部服务

详见 [integrated-platform/README.md](integrated-platform/README.md) 与 [integrated-platform/UPDATE-2026-11-22.md](integrated-platform/UPDATE-2026-11-22.md)。
