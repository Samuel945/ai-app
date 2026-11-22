import { callModel } from "../llmClient";
import { buildSystemPrompt } from "./prompts";
import { buildDefaultHooks, mergeHooks } from "./hooks";
import { buildToolDescriptors, getToolByName } from "./toolRouter";
import { checkToolPermission } from "./permissions";
import { makePlan, type AgentPlan } from "./planner";
import { runSubagent } from "./subagents";
import type { SubagentKind } from "./subagents/types";
import { pickBestSkill } from "../skills";
import type { SkillContext, SkillResult } from "../skills/types";
import type {
  AgentMessage,
  AgentRunInput,
  AgentRunResult,
  ToolCall,
  ToolTraceItem,
  ToolDescriptor,
  ToolHookContext,
  BeforeToolCallResult,
} from "./types";

function stringifyResult(value: any): string {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function buildUserContent(input: AgentRunInput): string {
  let content = input.userMessage;

  if (input.runRoot) {
    content += `\n\nrunRoot: ${input.runRoot}`;
  }

  if (input.taskType) {
    content += `\ntaskType: ${input.taskType}`;
  }

  return content;
}

async function callModelWithTimeout(
  messages: any[],
  tools: any[],
  timeoutMs = 60000
) {
  return await Promise.race([
    callModel(messages, tools),
    new Promise<never>((_, reject) =>
      setTimeout(
        () => reject(new Error(`callModel timeout after ${timeoutMs}ms`)),
        timeoutMs
      )
    ),
  ]);
}

function getToolsForModel(
  input: AgentRunInput,
  tools: ToolDescriptor[]
): ToolDescriptor[] {
  return tools.filter((tool) => {
    if (tool.enabledFor && tool.enabledFor.length > 0) {
      if (!input.taskType) return false;
      if (!tool.enabledFor.includes(input.taskType)) return false;
    }

    if (tool.name === "defect_analysis" && !input.runRoot) {
      return false;
    }

    return true;
  });
}

async function safeRunHook<T>(
  hookName: string,
  hookFn: ((ctx: any) => Promise<T | void> | T | void) | undefined,
  ctx: any
): Promise<T | void> {
  if (!hookFn) return;
  try {
    return await hookFn(ctx);
  } catch (error: any) {
    console.log(
      `[agent][hook:${hookName}] failed:`,
      error?.message || String(error)
    );
  }
}

function buildSkillContext(input: AgentRunInput): SkillContext {
  const anyInput = input as any;

  return {
    userMessage: input.userMessage,
    taskType: input.taskType,
    runRoot: input.runRoot ?? null,
    imageUrl: anyInput.imageUrl ?? null,
    imagePath: anyInput.imagePath ?? null,
    logs: anyInput.logs ?? null,
    metadata: {
      ...(anyInput.metadata ?? {}),
    },
  };
}

function buildSkillSystemContent(result: SkillResult): string {
  return [
    "【Skill 预处理结果】",
    JSON.stringify(result, null, 2),
    "",
    "【使用说明】",
    "1. 以上结果来自预处理 skill。",
    "2. 你应优先结合这些结果继续推理，不要重复做同样的分析。",
    "3. 如需进一步验证，再继续使用工具或子代理。",
  ].join("\n");
}

type VirtualSubagentToolName =
  | "subagent_vision_analysis"
  | "subagent_defect_analysis"
  | "subagent_report_generation"
  | "subagent_qa";

const VIRTUAL_SUBAGENTS: Array<{
  name: VirtualSubagentToolName;
  kind: SubagentKind;
  description: string;
  input_schema: any;
}> = [
  {
    name: "subagent_vision_analysis",
    kind: "vision_analysis",
    description: "调用视觉分析子代理，用于分析图片、截图、UI结果、可视化输出等。",
    input_schema: {
      type: "object",
      properties: {
        title: { type: "string", description: "子任务标题" },
        imageUrl: { type: "string", description: "图片URL" },
        imagePath: { type: "string", description: "图片本地路径" },
        note: { type: "string", description: "补充说明" },
      },
      additionalProperties: true,
    },
  },
  {
    name: "subagent_defect_analysis",
    kind: "defect_analysis",
    description: "调用排障子代理，用于对运行结果、日志、异常进行分析总结。",
    input_schema: {
      type: "object",
      properties: {
        title: { type: "string", description: "子任务标题" },
        runRoot: { type: "string", description: "运行目录" },
        log: { type: "string", description: "日志摘要" },
        note: { type: "string", description: "补充说明" },
      },
      additionalProperties: true,
    },
  },
  {
    name: "subagent_report_generation",
    kind: "report_generation",
    description: "调用报告生成子代理，输出结构化分析报告、Markdown报告或JSON报告。",
    input_schema: {
      type: "object",
      properties: {
        title: { type: "string", description: "子任务标题" },
        format: { type: "string", description: "报告格式，如 markdown/json" },
        content: { type: "string", description: "报告内容输入" },
      },
      additionalProperties: true,
    },
  },
  {
    name: "subagent_qa",
    kind: "qa",
    description: "调用问答子代理，用于对已知上下文进行追问式回答。",
    input_schema: {
      type: "object",
      properties: {
        question: { type: "string", description: "要问的问题" },
        context: { type: "string", description: "上下文" },
      },
      additionalProperties: true,
    },
  },
];

function buildSubagentToolDescriptors(): ToolDescriptor[] {
  return VIRTUAL_SUBAGENTS.map((item) => ({
    name: item.name,
    description: item.description,
    input_schema: item.input_schema,
  }));
}

function getVirtualSubagentKindByToolName(
  toolName: string
): SubagentKind | null {
  const found = VIRTUAL_SUBAGENTS.find((item) => item.name === toolName);
  return found ? found.kind : null;
}

function getVirtualSubagentDescriptorByToolName(
  toolName: string
): ToolDescriptor | null {
  const found = VIRTUAL_SUBAGENTS.find((item) => item.name === toolName);
  if (!found) return null;
  return {
    name: found.name,
    description: found.description,
    input_schema: found.input_schema,
  };
}

function buildPlanSystemContent(plan: AgentPlan): string {
  return [
    "【当前执行计划】",
    JSON.stringify(plan, null, 2),
    "",
    "【执行要求】",
    "1. 优先按照计划步骤执行。",
    "2. 如果计划中有需要工具的步骤，不要直接跳到最终回答。",
    "3. 尽量按顺序完成步骤。",
    "4. 如果某一步需要工具调用，请通过标准 tool_calls 发起，而不是只用文本描述。",
  ].join("\n");
}

function updatePlanStepStatus(
  plan: AgentPlan | null,
  toolName: string,
  status: "pending" | "running" | "done" | "failed"
) {
  if (!plan) return;
  for (const step of plan.steps) {
    if (step.tool === toolName) {
      step.status = status;
    }
  }
}

function hasPendingPlannedToolSteps(plan: AgentPlan | null): boolean {
  if (!plan) return false;
  return plan.steps.some((step) => step.tool && step.status === "pending");
}

function buildSubagentInput(
  input: AgentRunInput,
  toolCall: ToolCall
): Record<string, any> {
  const rawArgs =
    toolCall.arguments && typeof toolCall.arguments === "object"
      ? toolCall.arguments
      : { value: toolCall.arguments };

  return {
    ...rawArgs,
    _agent: {
      userMessage: input.userMessage,
      runRoot: input.runRoot ?? null,
      taskType: input.taskType ?? null,
    },
  };
}

export async function runAgent(input: AgentRunInput): Promise<AgentRunResult> {
  const maxSteps = input.maxSteps ?? 8;

  const hooks = mergeHooks(buildDefaultHooks(), input.hooks);

  console.log("[agent] build messages");

  // 1) 先做 Skill 预处理
  const skillContext = buildSkillContext(input);
  let activeSkill: any = null;
  let skillResult: SkillResult | null = null;

  try {
    activeSkill = pickBestSkill(skillContext);
    if (activeSkill) {
      console.log("[agent][skill] picked:", activeSkill.name);
      skillResult = await activeSkill.execute(skillContext);
      console.log("[agent][skill] result:", JSON.stringify(skillResult, null, 2));
    } else {
      console.log("[agent][skill] no matching skill");
    }
  } catch (error: any) {
    console.log("[agent][skill] failed:", error?.message || String(error));
    activeSkill = null;
    skillResult = null;
  }

  const allBuiltinTools = buildToolDescriptors();
  const builtinToolsForModel = getToolsForModel(input, allBuiltinTools);
  const virtualSubagentTools = buildSubagentToolDescriptors();
  const toolsForModel = [...builtinToolsForModel, ...virtualSubagentTools];

  console.log("[agent] tools:", toolsForModel.map((t) => t.name));

  // 2) 先规划，再执行
  let plan: AgentPlan | null = null;
  try {
    console.log("[agent] building plan...");

    const planningUserMessage =
      buildUserContent(input) +
      (skillResult ? `\n\n${buildSkillSystemContent(skillResult)}` : "");

    plan = await makePlan({
      userMessage: planningUserMessage,
      taskType: input.taskType ?? "general",
      availableTools: toolsForModel.map((t) => t.name),
    });

    console.log("[agent] plan:", JSON.stringify(plan, null, 2));
  } catch (error: any) {
    console.log("[agent][plan] failed:", error?.message || String(error));
  }

  const skillMessages: AgentMessage[] = skillResult
    ? [
        {
          role: "system",
          content: buildSkillSystemContent(skillResult),
        },
      ]
    : [];

  const planMessages: AgentMessage[] = plan
    ? [{ role: "system", content: buildPlanSystemContent(plan) }]
    : [];

  const messages: AgentMessage[] = [
    { role: "system", content: buildSystemPrompt() },
    ...skillMessages,
    ...planMessages,
    { role: "user", content: buildUserContent(input) },
  ];

  const toolTrace: ToolTraceItem[] = [];

  let defectAnalysisCalled = false;
  let planNudgeSent = false;

  for (let step = 0; step < maxSteps; step++) {
    console.log(`\n[agent] ===== step ${step + 1}/${maxSteps} =====`);

    // 一旦 builtin defect_analysis 调用过一次，后续不再提供 builtin tools，
    // 避免无限循环。
    const tools = defectAnalysisCalled ? [] : toolsForModel;

    console.log("[agent] calling model...");
    console.log(
      "[agent] tools sent to model:",
      tools.length ? tools.map((t) => t.name) : "(none)"
    );

    const resp = await callModelWithTimeout(messages, tools, 60000);

    console.log("[agent] model returned");
    console.log("[agent] text:", resp.text);
    console.log("[agent] toolCalls:", resp.toolCalls);

    const toolCalls = resp.toolCalls || [];

    // 没有工具调用：如果计划里还有待执行工具，先给模型一次“纠偏提醒”
    if (toolCalls.length === 0) {
      const finalAnswer = resp.text?.trim() || "";

      if (hasPendingPlannedToolSteps(plan) && !planNudgeSent) {
        planNudgeSent = true;

        if (finalAnswer) {
          messages.push({
            role: "assistant",
            content: finalAnswer,
          });
        }

        messages.push({
          role: "system",
          content:
            "注意：当前计划中仍有未完成的工具步骤。请优先发起相应的 tool_calls，不要直接结束回答。",
        });

        console.log(
          "[agent] plan still has pending tool steps, nudging model to continue"
        );
        continue;
      }

      if (finalAnswer) {
        messages.push({
          role: "assistant",
          content: finalAnswer,
        });
      }

      console.log("[agent] finished without tool calls");
      return {
        finalAnswer,
        messages,
        toolTrace,
      };
    }

    // 记录 assistant 这轮输出
    messages.push({
      role: "assistant",
      content: resp.text || null,
      tool_calls: resp.raw?.choices?.[0]?.message?.tool_calls ?? [],
    });

    // 执行工具
    for (const toolCall of toolCalls as ToolCall[]) {
      console.log(`[agent] executing tool: ${toolCall.name}`);

      const virtualSubagentKind = getVirtualSubagentKindByToolName(
        toolCall.name
      );
      const virtualSubagentDescriptor =
        getVirtualSubagentDescriptorByToolName(toolCall.name);

      const builtinTool = getToolByName(toolCall.name);

      const toolDescriptor: ToolDescriptor | null =
        virtualSubagentDescriptor ||
        (builtinTool
          ? {
              name: builtinTool.name,
              description: builtinTool.description,
              input_schema: builtinTool.input_schema,
            }
          : null);

      if (!toolDescriptor) {
        const err = {
          ok: false,
          error: `Tool not found: ${toolCall.name}`,
        };

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(err),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: toolCall.arguments,
          output: err,
          ok: false,
        });

        updatePlanStepStatus(plan, toolCall.name, "failed");

        console.log("[agent] tool not found");
        continue;
      }

      // builtin defect_analysis 只允许执行一次
      if (toolCall.name === "defect_analysis" && defectAnalysisCalled) {
        const err = {
          ok: false,
          error: "defect_analysis already called once; skipping repeated call",
        };

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(err),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: toolCall.arguments,
          output: err,
          ok: false,
        });

        updatePlanStepStatus(plan, toolCall.name, "failed");

        console.log("[agent] defect_analysis skipped (already called once)");
        continue;
      }

      // 权限检查
      const permission = checkToolPermission(
        input,
        toolDescriptor,
        toolCall.arguments
      );

      if (!permission.allowed) {
        const err = {
          ok: false,
          error: `Permission denied: ${permission.reason}`,
        };

        await safeRunHook("onPermissionDenied", hooks.onPermissionDenied, {
          step: step + 1,
          input,
          tool: builtinTool ?? toolDescriptor,
          toolCall,
          args: toolCall.arguments,
          reason: permission.reason || "Permission denied",
        });

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(err),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: toolCall.arguments,
          output: err,
          ok: false,
        });

        updatePlanStepStatus(plan, toolCall.name, "failed");

        console.log("[agent] permission denied:", permission.reason);
        continue;
      }

      let effectiveArgs = toolCall.arguments;

      const beforeResult = await safeRunHook<BeforeToolCallResult>(
        "beforeToolCall",
        hooks.beforeToolCall,
        {
          step: step + 1,
          input,
          tool: builtinTool ?? toolDescriptor,
          toolCall,
          args: effectiveArgs,
        } satisfies ToolHookContext
      );

      if (beforeResult?.skip) {
        const skipped = {
          ok: false,
          skipped: true,
          reason: beforeResult.reason || "skipped by beforeToolCall",
        };

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(skipped),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: effectiveArgs,
          output: skipped,
          ok: false,
        });

        updatePlanStepStatus(plan, toolCall.name, "failed");

        console.log("[agent] tool skipped by beforeToolCall:", beforeResult.reason);
        continue;
      }

      if (
        beforeResult &&
        Object.prototype.hasOwnProperty.call(beforeResult, "args")
      ) {
        effectiveArgs = beforeResult.args;
      }

      const startedAt = Date.now();

      try {
        updatePlanStepStatus(plan, toolCall.name, "running");

        let output: any;

        // 1) subagent 虚拟工具
        if (virtualSubagentKind) {
          output = await runSubagent({
            kind: virtualSubagentKind,
            title:
              (effectiveArgs && (effectiveArgs as any).title) ||
              toolCall.name ||
              "subagent task",
            input: buildSubagentInput(input, {
              ...toolCall,
              arguments: effectiveArgs,
            }),
          });
        } else {
          // 2) builtin 工具
          if (!builtinTool?.exec) {
            throw new Error(`Tool exec is missing: ${toolCall.name}`);
          }

          output = await builtinTool.exec(effectiveArgs);

          if (toolCall.name === "defect_analysis") {
            defectAnalysisCalled = true;
          }
        }

        const elapsedMs = Date.now() - startedAt;

        await safeRunHook("afterToolCall", hooks.afterToolCall, {
          step: step + 1,
          input,
          tool: builtinTool ?? toolDescriptor,
          toolCall,
          args: effectiveArgs,
          output,
          elapsedMs,
        });

        console.log(`[agent] tool ${toolCall.name} done`);
        console.log("[agent] tool output:", output);

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(output),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: effectiveArgs,
          output,
          ok: Boolean(output?.ok ?? true),
        });

        updatePlanStepStatus(
          plan,
          toolCall.name,
          output?.ok === false ? "failed" : "done"
        );
      } catch (error: any) {
        const elapsedMs = Date.now() - startedAt;
        const err = {
          ok: false,
          error: error?.message || String(error),
        };

        await safeRunHook("onToolError", hooks.onToolError, {
          step: step + 1,
          input,
          tool: builtinTool ?? toolDescriptor,
          toolCall,
          args: effectiveArgs,
          error,
          elapsedMs,
        });

        console.log(`[agent] tool ${toolCall.name} failed:`, err);

        messages.push({
          role: "tool",
          tool_call_id: toolCall.id,
          content: stringifyResult(err),
        });

        toolTrace.push({
          toolName: toolCall.name,
          input: effectiveArgs,
          output: err,
          ok: false,
        });

        updatePlanStepStatus(plan, toolCall.name, "failed");
      }
    }
  }

  throw new Error(`Agent exceeded max steps (${maxSteps}).`);
}