import 'dotenv/config';

import * as http from 'node:http';
import { readFile } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';

import { SkillsManager } from '../src/core/skills/manager';
import { ContextManager } from '../src/core/context/manager';
import { HookManager } from '../src/core/hooks/manager';
import { PermissionManager } from '../src/core/permissions/manager';
import { MemoryManager } from '../src/core/memory/manager';
import { TaskManager } from '../src/core/tasks/manager';
import { SubtaskManager } from '../src/core/subtasks/manager';
import { MultiAgentOrchestrator } from '../src/core/agents/orchestrator';

import {
  RecoveryManager,
  PluginManager,
  loadSkillBundles,
  buildSharedPrompts,
  buildSkillsPrompt,
  buildPluginExecutionPrompt,
  mergeSubtaskResults,
  runOrchestratorWithRecovery,
  runSelectedPlugins,
  selectRelevantSkills,
  debugSkillRanking,
  getVisionBridgeBaseUrl,
} from './getting-started';

// =========================
// 运行时（单例）
// =========================
const PORT = Number(process.env.AGENT_CONSOLE_PORT || '8766');
const HEADLESS_APPROVE = String(process.env.AGENT_HEADLESS_APPROVE || '1') === '1';

const skillsManager = new SkillsManager();
const contextManager = new ContextManager('./.kode/context.json', {
  maxTurns: 8,
  maxSummaryChars: 3000,
  maxFacts: 12,
});
const hookManager = new HookManager({
  logFilePath: './.kode/hooks-audit.json',
  maxEntries: 300,
});
const permissionManager = new PermissionManager({ maxRecords: 20 });
const memoryManager = new MemoryManager({
  logFilePath: './.kode/memory.json',
  maxItems: 200,
});
const taskManager = new TaskManager({
  logFilePath: './.kode/tasks.json',
  maxItems: 200,
});
const subtaskManager = new SubtaskManager({
  logFilePath: './.kode/subtasks.json',
  maxItems: 300,
});
const recoveryManager = new RecoveryManager({
  maxContinuationAttempts: 2,
  maxCompactAttempts: 2,
  maxTransportAttempts: 3,
  backoffBaseMs: 300,
  backoffMaxMs: 5000,
});
const pluginManager = new PluginManager({
  manifestPath: './.kode/plugins.json',
  maxTopK: 3,
});

const askYesNo = async (): Promise<boolean> => {
  // 无头服务模式：由 AGENT_HEADLESS_APPROVE 控制是否自动放行
  return HEADLESS_APPROVE;
};

const orchestrator = new MultiAgentOrchestrator({
  hookManager,
  permissionManager,
  askYesNo,
  storePath: './.kode',
});

let allSkills: Awaited<ReturnType<SkillsManager['getSkillsMetadata']>> = [];

async function initRuntime(): Promise<void> {
  allSkills = await skillsManager.getSkillsMetadata();
  await contextManager.load();
  await hookManager.load();
  await hookManager.emit('session_start', 'console server started');
  await memoryManager.load();
  await memoryManager.save();
  await taskManager.load();
  await taskManager.save();
  await subtaskManager.load();
  await subtaskManager.save();
  await pluginManager.load();
  console.log('[console-server] runtime ready');
  console.log(`[console-server] skills: ${allSkills.map((s) => s.name).join(', ') || 'none'}`);
  console.log(
    `[console-server] plugins: ${pluginManager.getAllPlugins().map((p) => p.name).join(', ') || 'none'}`
  );
  console.log(`[console-server] vision bridge: ${getVisionBridgeBaseUrl()}`);
}

// =========================
// 单次提问执行管线（与 getting-started.ts CLI 保持一致）
// =========================
let queue: Promise<unknown> = Promise.resolve();

async function runQuestion(userInput: string): Promise<{
  ok: boolean;
  taskId: string;
  answer: string;
  elapsedMs: number;
  skills: string[];
  plugins: { id: string; name: string; status: string }[];
  error?: string;
}> {
  const startedAt = performance.now();

  const task = taskManager.createTask({
    sourceInput: userInput,
    title: userInput.length > 28 ? `${userInput.slice(0, 28)}...` : userInput,
    description: userInput,
    priority: 'normal',
  });
  await taskManager.save();

  await hookManager.emit('task_created', 'task created', { taskId: task.id, title: task.title });
  taskManager.startTask(task.id);
  await taskManager.save();

  await hookManager.emit('task_started', 'task started', { taskId: task.id, title: task.title });
  await hookManager.emit('workflow_started', 'workflow started', {
    taskId: task.id,
    input: userInput,
    startedAt: new Date().toISOString(),
  });

  contextManager.observeUserInput(userInput);
  contextManager.recordUser(userInput);
  await contextManager.save();

  await hookManager.emit('context_updated', 'context updated', {
    activeGoal: contextManager.getState().activeGoal,
    facts: contextManager.getState().facts,
  });

  const memoryChanged = memoryManager.recordFromUserInput(userInput);
  if (memoryChanged) {
    await memoryManager.save();
    await hookManager.emit('memory_updated', 'memory updated', {
      recent: memoryManager.getRecentMemories(10),
    });
  }

  const skillsToUse = selectRelevantSkills(userInput, allSkills);
  await hookManager.emit('skill_selected', 'skills selected', {
    skills: skillsToUse.map((s) => s.name),
  });

  const skillBundles = await loadSkillBundles(skillsManager, skillsToUse);

  const contextPrompt = contextManager.buildContextPrompt();
  const memoryPrompt = memoryManager.buildMemoryPrompt();
  const taskPrompt = taskManager.buildTaskPrompt();
  const subtaskPrompt = subtaskManager.buildSubtaskPrompt(task.id);
  const auditPrompt = hookManager.buildAuditPrompt();
  const permissionPrompt = permissionManager.buildPermissionsPrompt();
  const skillsPrompt = buildSkillsPrompt(skillBundles);

  const selectedPlugins = pluginManager.selectRelevantPlugins(userInput);
  const pluginPrompt = pluginManager.buildPluginPrompt(selectedPlugins);

  await hookManager.emit('plugin_selected', 'plugins selected', {
    userInput,
    plugins: selectedPlugins.map((p) => ({ id: p.id, name: p.name, score: p.score })),
  });

  const pluginExecutions = await runSelectedPlugins({
    userInput,
    selectedPlugins,
    taskManager,
    memoryManager,
    askYesNo,
    hookManager,
    workspaceRoot: process.cwd(),
  });

  const pluginExecutionPrompt = buildPluginExecutionPrompt(pluginExecutions);

  const subtasks = subtaskManager.createFromTask(task.id, userInput);
  await subtaskManager.save();

  for (const subtask of subtasks) {
    await hookManager.emit('subtask_created', 'subtask created', {
      taskId: task.id,
      subtaskId: subtask.id,
      title: subtask.title,
    });
  }

  const sharedPrompts = buildSharedPrompts({
    contextPrompt: [contextPrompt, pluginPrompt, pluginExecutionPrompt].filter(Boolean).join('\n\n'),
    memoryPrompt,
    taskPrompt,
    subtaskPrompt,
    auditPrompt,
    permissionPrompt,
    skillsPrompt,
    pluginExecutionPrompt,
  });

  const subtaskResults = await Promise.all(
    subtasks.map(async (subtask) => {
      subtaskManager.start(subtask.id);
      await subtaskManager.save();

      await hookManager.emit('subtask_started', 'subtask started', {
        taskId: task.id,
        subtaskId: subtask.id,
        title: subtask.title,
      });

      try {
        const result = await runOrchestratorWithRecovery({
          orchestrator,
          recoveryManager,
          userInput: subtask.description,
          shared: sharedPrompts,
          label: `subtask:${subtask.id}`,
          hookManager,
        });

        const output = result.finalAnswer || result.plannerOutput || 'none';
        subtaskManager.complete(subtask.id, output);
        await subtaskManager.save();

        await hookManager.emit('subtask_completed', 'subtask completed', {
          taskId: task.id,
          subtaskId: subtask.id,
          title: subtask.title,
        });

        return { title: subtask.title, output, status: 'done' };
      } catch (error) {
        const errorText = error instanceof Error ? error.message : String(error);
        subtaskManager.fail(subtask.id, errorText);
        await subtaskManager.save();

        await hookManager.emit('subtask_failed', 'subtask failed', {
          taskId: task.id,
          subtaskId: subtask.id,
          title: subtask.title,
          error: errorText,
        });

        return { title: subtask.title, output: `错误：${errorText}`, status: 'failed' };
      }
    })
  );

  const finalAnswer =
    subtasks.length > 1 ? mergeSubtaskResults(subtaskResults) : subtaskResults[0]?.output || 'none';

  const elapsedMs = Number((performance.now() - startedAt).toFixed(2));

  if (finalAnswer) {
    taskManager.completeTask(task.id, finalAnswer);
    await taskManager.save();

    await hookManager.emit('task_completed', 'task completed', {
      taskId: task.id,
      title: task.title,
      status: 'done',
      elapsedMs,
    });
    await hookManager.emit('workflow_completed', 'workflow completed', {
      taskId: task.id,
      input: userInput,
      elapsedMs,
      outputLength: finalAnswer.length,
    });

    contextManager.recordAssistant(finalAnswer);
    await contextManager.save();
  }

  await hookManager.emit('assistant_output', 'assistant finished', {
    outputLength: finalAnswer.length,
  });

  return {
    ok: true,
    taskId: task.id,
    answer: finalAnswer,
    elapsedMs,
    skills: skillsToUse.map((s) => s.name),
    plugins: pluginExecutions.map((p) => ({
      id: p.pluginId,
      name: p.pluginName,
      status: p.status,
    })),
  };
}

async function runQuestionSerialized(userInput: string): Promise<ReturnType<typeof runQuestion>> {
  const next = queue.then(() => runQuestion(userInput));
  queue = next.catch(() => undefined);
  return next;
}

// =========================
// HTTP 服务
// =========================
function readBody(req: http.IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    let data = '';
    req.on('data', (chunk) => {
      data += chunk;
      if (data.length > 2 * 1024 * 1024) {
        reject(new Error('body too large'));
        req.destroy();
      }
    });
    req.on('end', () => resolve(data));
    req.on('error', reject);
  });
}

function sendJson(res: http.ServerResponse, status: number, payload: unknown): void {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
  });
  res.end(body);
}

async function readJsonFileSafe(filePath: string): Promise<unknown> {
  try {
    const raw = await readFile(filePath, 'utf8');
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

async function handleRequest(req: http.IncomingMessage, res: http.ServerResponse): Promise<void> {
  const url = new URL(req.url || '/', `http://127.0.0.1:${PORT}`);
  const pathname = url.pathname;

  if (req.method === 'OPTIONS') {
    res.writeHead(204, {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
    });
    res.end();
    return;
  }

  if (req.method === 'GET' && (pathname === '/health' || pathname === '/')) {
    sendJson(res, 200, {
      ok: true,
      service: 'agent-console-server',
      skills: allSkills.map((s) => s.name),
      plugins: pluginManager.getAllPlugins().map((p) => p.name),
      vision_bridge: getVisionBridgeBaseUrl(),
      headless_approve: HEADLESS_APPROVE,
    });
    return;
  }

  if (req.method === 'GET' && pathname === '/agent/status') {
    const tasks = await readJsonFileSafe('./.kode/tasks.json');
    const memory = await readJsonFileSafe('./.kode/memory.json');
    const hooks = await readJsonFileSafe('./.kode/hooks-audit.json');
    sendJson(res, 200, {
      ok: true,
      tasks: tasks ?? null,
      memory: memory ?? null,
      hooks_recent: hooks ?? null,
    });
    return;
  }

  if (req.method === 'POST' && pathname === '/agent/ask') {
    try {
      const raw = await readBody(req);
      const parsed = JSON.parse(raw) as { question?: string };
      const question = String(parsed.question ?? '').trim();
      if (!question) {
        sendJson(res, 400, { ok: false, error: 'question 不能为空' });
        return;
      }
      const result = await runQuestionSerialized(question);
      sendJson(res, 200, result);
    } catch (error) {
      sendJson(res, 500, {
        ok: false,
        error: error instanceof Error ? error.message : String(error),
      });
    }
    return;
  }

  sendJson(res, 404, { ok: false, error: `unknown endpoint: ${req.method} ${pathname}` });
}

initRuntime()
  .then(() => {
    const server = http.createServer((req, res) => {
      handleRequest(req, res).catch((error) => {
        sendJson(res, 500, { ok: false, error: error instanceof Error ? error.message : String(error) });
      });
    });

    server.listen(PORT, '0.0.0.0', () => {
      console.log(`[console-server] listening on http://0.0.0.0:${PORT}`);
      console.log(`[console-server] POST /agent/ask { "question": "..." }`);
    });
  })
  .catch((error) => {
    console.error('[console-server] 启动失败：', error);
    process.exit(1);
  });
