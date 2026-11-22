import {
  Agent,
  AgentTemplateRegistry,
  JSONStore,
  ToolRegistry,
  SandboxFactory,
  builtin,
} from '@shareai-lab/kode-sdk';

import type { HookManager } from '../hooks/manager';
import type { PermissionManager } from '../permissions/manager';
import type { SharedPrompts, WorkerRole, WorkerRunResult, OrchestrationResult } from './types';
import { createDemoModelProvider } from '../../../examples/shared/demo-model';
import { SystemPromptBuilder } from '../prompt/system-prompt-builder';

type PermissionAskFn = (question: string) => Promise<boolean>;

type OrchestratorOptions = {
  hookManager: HookManager;
  permissionManager: PermissionManager;
  askYesNo: PermissionAskFn;
  storePath?: string;
};

const systemPromptBuilder = new SystemPromptBuilder();

function normalizeText(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function includesAny(text: string, keywords: string[]): boolean {
  const q = normalizeText(text);
  return keywords.some((kw) => q.includes(normalizeText(kw)));
}

function chooseWorkerRoles(userInput: string): WorkerRole[] {
  const roles = new Set<WorkerRole>();
  const q = normalizeText(userInput);

  const repoKeywords = [
    '仓库',
    '项目结构',
    '目录',
    '入口文件',
    '分析仓库',
    '分析项目',
    '找入口',
    '代码结构',
    'repo',
    'project',
    'structure',
    'inspect',
    'scan',
  ];

  const fileKeywords = [
    '读取文件',
    '查看文件',
    '总结文件',
    '分析文件',
    'file',
    'read',
    'summarize',
    'summary',
  ];

  const execKeywords = [
    '运行',
    '执行',
    'bash',
    'shell',
    '终端',
    '命令',
    'npm',
    'pnpm',
    'node',
    'test',
    'build',
  ];

  if (includesAny(q, repoKeywords)) roles.add('repo_analyzer');
  if (includesAny(q, fileKeywords)) roles.add('file_reader');
  if (includesAny(q, execKeywords)) roles.add('executor');

  if (roles.size === 0) {
    roles.add('general');
  }

  return [...roles];
}

function rolePrompt(role: WorkerRole): string {
  switch (role) {
    case 'planner':
      return [
        '你是 Planner 规划器。',
        '你的任务：把用户需求整理成可执行计划。',
        '要求：输出简洁、结构化、不要直接回答最终结果。',
        '如果任务不复杂，也要给出最小可行计划。',
      ].join('\n');

    case 'repo_analyzer':
      return [
        '你是 repo_analyzer。',
        '你的任务：分析仓库结构、入口文件、模块职责、依赖关系。',
        '优先从“仓库结构”和“关键文件”角度给出结论。',
        '不要编造未确认的信息。',
      ].join('\n');

    case 'file_reader':
      return [
        '你是 file_reader。',
        '你的任务：阅读文件、提炼职责、总结关键逻辑。',
        '如果用户要求总结某个文件，请直接给出分点总结。',
        '不要扩展到无关内容。',
      ].join('\n');

    case 'executor':
      return [
        '你是 executor。',
        '你的任务：处理需要运行命令、执行操作、检查结果的内容。',
        '如果需要破坏性操作，必须严格遵守权限边界。',
        '优先给出安全方案。',
      ].join('\n');

    case 'synthesizer':
      return [
        '你是 synthesizer。',
        '你的任务：综合 planner 和各 worker 的输出，生成最终给用户的回答。',
        '要求：中文回答，先结论后步骤。',
        '输出要统一、清晰、可执行。',
      ].join('\n');

    case 'general':
    default:
      return [
        '你是 general worker。',
        '你的任务：直接回答用户问题，必要时结合上下文、记忆、技能和审计信息。',
        '中文回答，先结论后步骤。',
      ].join('\n');
  }
}

function buildSystemPrompt(role: WorkerRole, shared: SharedPrompts): string {
  return systemPromptBuilder.build({
    core: rolePrompt(role),
    tools: [
      '当前 agent 已注册内置工具（如 fs / bash / todo），由权限系统统一控制访问。',
      '工具调用必须遵守安全边界，不允许绕过权限和审计流程。',
    ].join('\n'),
    skills: shared.skillsPrompt,
    memory: shared.memoryPrompt,
    projectRules: [
      shared.permissionPrompt,
      '中文回答，先结论后步骤。',
      '遵守 hooks 审计和任务流转。',
      '不要编造未确认的信息。',
    ]
      .filter(Boolean)
      .join('\n\n'),
    dynamic: [
      shared.contextPrompt,
      shared.auditPrompt,
    ]
      .filter(Boolean)
      .join('\n\n'),
  });
}

function registerBuiltinTools(toolRegistry: ToolRegistry): string[] {
  const toolNames: string[] = [];

  const toolGroups = [builtin.fs(), builtin.bash(), builtin.todo()];

  for (const group of toolGroups) {
    for (const tool of group) {
      toolRegistry.register(tool.name, () => tool);
      toolNames.push(tool.name);
    }
  }

  return toolNames;
}

async function createAgentWithPrompt(systemPrompt: string, storePath: string) {
  const provider = createDemoModelProvider();

  const store = new JSONStore(storePath);
  const templates = new AgentTemplateRegistry();
  const tools = new ToolRegistry();
  const sandboxFactory = new SandboxFactory();

  const toolNames = registerBuiltinTools(tools);
  const templateId = `agent-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

  templates.register({
    id: templateId,
    systemPrompt,
    tools: toolNames,
  });

  const agent = await Agent.create(
    { templateId },
    {
      store,
      templateRegistry: templates,
      toolRegistry: tools,
      sandboxFactory,
      modelFactory: () => provider,
    }
  );

  return agent;
}

async function attachPermissionBridge(
  agent: Agent,
  permissionManager: PermissionManager,
  hookManager: HookManager,
  askYesNo: PermissionAskFn
) {
  agent.on('permission_required', async (event) => {
    const toolName = String(event.call.name ?? 'unknown');
    const review = permissionManager.decide(toolName);

    let finalDecision = review.decision;

    if (review.decision === 'ask') {
      const ok = await askYesNo(
        `\n[Permission] 工具 ${toolName} 需要确认，是否允许？(y/N) `
      );
      finalDecision = ok ? 'allow' : 'deny';
    }

    permissionManager.record({
      ...review,
      decision: finalDecision,
    });

    await hookManager.emit('permission_required', 'permission reviewed', {
      tool: toolName,
      category: review.category,
      decision: finalDecision,
      reason: review.reason,
    });

    if (finalDecision === 'allow') {
      await event.respond('allow');
    } else {
      await event.respond('deny');
    }
  });
}

async function runAgentOnce(params: {
  role: WorkerRole;
  userMessage: string;
  shared: SharedPrompts;
  hookManager: HookManager;
  permissionManager: PermissionManager;
  askYesNo: PermissionAskFn;
  storePath: string;
}) {
  const { role, userMessage, shared, hookManager, permissionManager, askYesNo, storePath } = params;

  const systemPrompt = buildSystemPrompt(role, shared);
console.log('[System Prompt Preview]', systemPrompt.slice(0, 400));

  const agent = await createAgentWithPrompt(systemPrompt, storePath);
  await attachPermissionBridge(agent, permissionManager, hookManager, askYesNo);

  let output = '';

  const streamTask = (async () => {
    for await (const envelope of agent.subscribe(['progress'])) {
      const ev = envelope.event;

      if (ev.type === 'text_chunk') {
        output += ev.delta;
      }

      if (ev.type === 'done') {
        break;
      }
    }
  })();

  await agent.send(userMessage);
  await streamTask;

  return output.trim();
}

export class MultiAgentOrchestrator {
  private readonly hookManager: HookManager;
  private readonly permissionManager: PermissionManager;
  private readonly askYesNo: PermissionAskFn;
  private readonly storePath: string;

  constructor(options: OrchestratorOptions) {
    this.hookManager = options.hookManager;
    this.permissionManager = options.permissionManager;
    this.askYesNo = options.askYesNo;
    this.storePath = options.storePath ?? './.kode';
  }

  async run(userInput: string, shared: SharedPrompts): Promise<OrchestrationResult> {
    const plannerOutput = await runAgentOnce({
      role: 'planner',
      userMessage: [
        '请为下面的用户需求生成一个简短执行计划。',
        '输出格式：',
        '1. 目标',
        '2. 步骤',
        '3. 风险',
        '4. 需要的能力',
        '',
        `用户需求：${userInput}`,
      ].join('\n'),
      shared,
      hookManager: this.hookManager,
      permissionManager: this.permissionManager,
      askYesNo: this.askYesNo,
      storePath: this.storePath,
    });

    const workerRoles = chooseWorkerRoles(userInput);

    const workerResults: WorkerRunResult[] = [];

    for (const role of workerRoles) {
      const output = await runAgentOnce({
        role,
        userMessage: [
          `用户原始需求：${userInput}`,
          '',
          '规划器输出：',
          plannerOutput || 'none',
          '',
          '请根据你的角色职责给出结果。',
        ].join('\n'),
        shared,
        hookManager: this.hookManager,
        permissionManager: this.permissionManager,
        askYesNo: this.askYesNo,
        storePath: this.storePath,
      });

      workerResults.push({ role, output });
    }

    const finalAnswer = await runAgentOnce({
      role: 'synthesizer',
      userMessage: [
        '请把下面内容整理成最终回答给用户。',
        '',
        `用户原始需求：${userInput}`,
        '',
        '规划器输出：',
        plannerOutput || 'none',
        '',
        '各 worker 输出：',
        ...workerResults.map((r) => `[${r.role}]\n${r.output || 'none'}`),
        '',
        '要求：中文回答，先结论后步骤，尽量简洁但完整。',
      ].join('\n'),
      shared,
      hookManager: this.hookManager,
      permissionManager: this.permissionManager,
      askYesNo: this.askYesNo,
      storePath: this.storePath,
    });

    return {
      plannerOutput,
      workerResults,
      finalAnswer,
    };
  }
}