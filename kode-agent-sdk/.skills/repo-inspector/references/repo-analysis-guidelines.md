# Repo Analysis Guidelines

## 目标
帮助 Agent 快速分析一个仓库，并输出结构化结论。

## 分析顺序
1. 先看根目录
2. 找入口文件
3. 找配置文件
4. 找核心模块
5. 汇总功能职责
6. 标记风险点和待确认项

## 优先关注的文件
- package.json
- tsconfig.json
- README.md
- src/
- examples/
- .env.example

## 输出建议
- 先给结论
- 再给依据
- 最后给建议
- 不要臆测没有读取过的内容