# Agent 层面量化指标

## 运行概况
- Hook 事件数：300
- workflow 完成率：0.75
- 平均 workflow 耗时（ms）：144719.41
- task 完成率：0.0
- 平均 task 耗时（ms）：144719.41
- subtask 完成率：0.0
- 平均 subtask 耗时（ms）：144625.53

## 工具调用
- 工具调用总次数：32
- 工具成功率：0.5
- 工具阻断率：0.2188
- 工具跳过率：0.0938
- 工具审批率：0.0
- 工具错误率：0.1875
- 平均 plugin 耗时（ms）：1329.9162

## 恢复能力
- recovery 决策次数：0
- recovery retry 次数：0
- recovery 成功率：None
- 平均 recovery 耗时（ms）：None
- recovery 策略分布：{}

## 记忆 / 上下文
- memory 条目数：0
- memory 更新次数：0
- context 更新次数：21
- context turn 数：0
- assistant 输出次数：19
- 平均 assistant 输出长度：1045.3684

## 代码结构量化
- 默认 skill 数：0
- Vision Bridge 工具数：0
- Vision Bridge HTTP 接口数：0
- 恢复策略数：4

## 可直接粘到简历里的写法
- 搭建 Agent Runtime，工具调用成功率达到 **0.5**，任务完成率达到 **0.0**。
- 通过 recovery 机制（compact/backoff/continue/fail）支持长链路任务稳定执行，recovery 成功率达到 **None**。
- 全链路平均 workflow 耗时 **144719.41 ms**，平均 subtask 耗时 **144625.53 ms**。
- 已接入 **0** 个 Vision Bridge 接口，形成标准化视觉结果读取链路。