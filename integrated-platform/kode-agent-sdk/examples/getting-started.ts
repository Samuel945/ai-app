import 'dotenv/config';

import * as readline from 'readline/promises';
import { stdin as input, stdout as output } from 'process';
import { existsSync } from 'node:fs';
import { readFile, readdir, stat } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import * as path from 'node:path';
import { performance } from 'node:perf_hooks';

import { SkillsManager } from '../src/core/skills/manager';
import { ContextManager } from '../src/core/context/manager';
import { HookManager } from '../src/core/hooks/manager';
import { PermissionManager } from '../src/core/permissions/manager';
import { MemoryManager } from '../src/core/memory/manager';
import { TaskManager } from '../src/core/tasks/manager';
import { SubtaskManager } from '../src/core/subtasks/manager';
import { MultiAgentOrchestrator } from '../src/core/agents/orchestrator';

const execFileAsync = promisify(execFile);

export type SkillMeta = {
  name: string;
  description: string;
  tags?: string[];
  whenToUse?: string[];
};

export type SharedPromptBundle = {
  contextPrompt: string;
  memoryPrompt: string;
  auditPrompt: string;
  permissionPrompt: string;
  skillsPrompt: string;
  pluginExecutionPrompt: string;
};

export type OrchestrationRunResult = Awaited<ReturnType<MultiAgentOrchestrator['run']>>;

type RecoveryKind = 'continue' | 'compact' | 'backoff' | 'fail';

type RecoveryDecision = {
  kind: RecoveryKind;
  reason: string;
  match?: string;
};

export type PluginCapability = 'fs' | 'bash' | 'http' | 'memory' | 'task' | 'custom';

export type PluginManifest = {
  id: string;
  name: string;
  description: string;
  version?: string;
  enabled?: boolean;
  keywords?: string[];
  capabilities?: PluginCapability[];
  commands?: string[];
  references?: string[];
  prompt?: string;
};

export type SelectedPlugin = PluginManifest & {
  score: number;
  reason: string;
};

export type PluginExecutionResult = {
  pluginId: string;
  pluginName: string;
  status: 'done' | 'skipped' | 'blocked' | 'needs-approval';
  output: string;
};

export class RecoveryManager {
  private readonly maxContinuationAttempts: number;
  private readonly maxCompactAttempts: number;
  private readonly maxTransportAttempts: number;
  private readonly backoffBaseMs: number;
  private readonly backoffMaxMs: number;

  constructor(options: {
    maxContinuationAttempts?: number;
    maxCompactAttempts?: number;
    maxTransportAttempts?: number;
    backoffBaseMs?: number;
    backoffMaxMs?: number;
  } = {}) {
    this.maxContinuationAttempts = options.maxContinuationAttempts ?? 2;
    this.maxCompactAttempts = options.maxCompactAttempts ?? 2;
    this.maxTransportAttempts = options.maxTransportAttempts ?? 3;
    this.backoffBaseMs = options.backoffBaseMs ?? 300;
    this.backoffMaxMs = options.backoffMaxMs ?? 5000;
  }

  private normalizeText(text: string): string {
    return text.toLowerCase().replace(/\s+/g, ' ').trim();
  }

  private includesAny(text: string, keywords: string[]): string | undefined {
    const q = this.normalizeText(text);
    return keywords.find((kw) => q.includes(this.normalizeText(kw)));
  }

  private extractErrorText(error: unknown): string {
    if (error instanceof Error) return error.message || error.name || 'unknown error';
    return String(error ?? 'unknown error');
  }

  decide(error: unknown): RecoveryDecision {
    const text = this.normalizeText(this.extractErrorText(error));

    const compactMatch = this.includesAny(text, [
      'prompt too long',
      'context too long',
      'context window',
      'maximum context',
      'input too long',
      'token limit',
      'too many tokens',
      'exceeds the context window',
      'context length',
      'prompt length',
    ]);

    if (compactMatch) {
      return {
        kind: 'compact',
        reason: '检测到上下文过长或 prompt 超限，适合先压缩再重试',
        match: compactMatch,
      };
    }

    const backoffMatch = this.includesAny(text, [
      'timeout',
      'timed out',
      'etimedout',
      'econnreset',
      'econnrefused',
      'rate limit',
      'rate limited',
      '429',
      'temporarily unavailable',
      'unavailable',
      'network error',
      'socket hang up',
      'fetch failed',
      'connection reset',
      'closed unexpectedly',
    ]);

    if (backoffMatch) {
      return {
        kind: 'backoff',
        reason: '检测到临时网络/服务抖动，适合退避重试',
        match: backoffMatch,
      };
    }

    const continueMatch = this.includesAny(text, [
      'truncated',
      'max_tokens',
      'output truncated',
      'incomplete',
      'premature end',
      'cut off',
      'continue from',
    ]);

    if (continueMatch) {
      return {
        kind: 'continue',
        reason: '检测到输出中断或截断，适合继续生成',
        match: continueMatch,
      };
    }

    return {
      kind: 'fail',
      reason: '未识别为可恢复错误，交给上层失败处理',
    };
  }

  canRetry(kind: RecoveryKind, attempt: number): boolean {
    const limit = this.getLimit(kind);
    return attempt <= limit;
  }

  getLimit(kind: RecoveryKind): number {
    switch (kind) {
      case 'continue':
        return this.maxContinuationAttempts;
      case 'compact':
        return this.maxCompactAttempts;
      case 'backoff':
        return this.maxTransportAttempts;
      case 'fail':
      default:
        return 0;
    }
  }

  getMaxAttempts(): number {
    return Math.max(
      this.maxContinuationAttempts,
      this.maxCompactAttempts,
      this.maxTransportAttempts,
      1
    );
  }

  getBackoffDelayMs(attempt: number): number {
    const raw = this.backoffBaseMs * 2 ** Math.max(0, attempt - 1);
    return Math.min(raw, this.backoffMaxMs);
  }
}

export class PluginManager {
  private readonly manifestPath: string;
  private readonly maxTopK: number;
  private plugins: PluginManifest[] = [];

  private static readonly DEFAULT_PLUGINS: PluginManifest[] = [
    {
      id: 'filesystem-ops',
      name: 'Filesystem Ops',
      description: '读取、分析、整理本地文件与目录结构',
      version: '1.0.0',
      enabled: true,
      keywords: ['file', 'fs', 'read', 'directory', 'folder', 'path', '目录', '文件', '读取'],
      capabilities: ['fs'],
      commands: ['list files', 'read file', 'scan tree'],
      references: [],
      prompt: '当用户涉及文件读取、目录浏览、项目结构分析、源码定位时优先考虑该插件。',
    },
    {
      id: 'shell-ops',
      name: 'Shell Ops',
      description: '执行脚本、命令、批处理类任务',
      version: '1.0.0',
      enabled: true,
      keywords: ['bash', 'shell', 'command', 'terminal', 'run', '执行', '命令', '终端'],
      capabilities: ['bash'],
      commands: ['run command', 'execute script'],
      references: [],
      prompt: '当用户需要运行命令、执行脚本、检查环境、构建或调试时优先考虑该插件。',
    },
    {
      id: 'task-tracker',
      name: 'Task Tracker',
      description: '任务拆分、状态追踪、结果汇总',
      version: '1.0.0',
      enabled: true,
      keywords: ['task', 'todo', 'plan', 'subtask', '任务', '计划', '拆分', '跟踪'],
      capabilities: ['task'],
      commands: ['create task', 'update task', 'complete task'],
      references: [],
      prompt: '当用户要求分解任务、追踪进度、汇总结果时优先考虑该插件。',
    },
    {
      id: 'memory-store',
      name: 'Memory Store',
      description: '保存偏好、事实、长期记忆',
      version: '1.0.0',
      enabled: true,
      keywords: ['memory', 'remember', 'preference', 'fact', '记忆', '偏好', '保存'],
      capabilities: ['memory'],
      commands: ['save memory', 'load memory'],
      references: [],
      prompt: '当用户要求保存偏好、记住事实、回忆上下文时优先考虑该插件。',
    },
    {
      id: 'vision-http-bridge',
      name: 'Vision HTTP Bridge',
      description: '通过本地 HTTP 桥接读取最新视觉运行结果、当前结果和汇总分析',
      version: '1.0.0',
      enabled: true,
      keywords: [
        'vision',
        'visual',
        '视觉',
        '缺陷',
        'OK',
        'NG',
        '误判',
        'ROI',
        '最新',
        'latest',
        'current',
        'summary',
        'bundle',
        'charts',
        'files',
        'ask',
        '分析报告',
        '运行结果',
        '图表',
        '文件',
      ],
      capabilities: ['http'],
      commands: ['read latest vision run', 'read current vision result', 'ask vision bridge'],
      references: [],
      prompt:
        '当用户提到视觉结果、最新 run、当前结果、汇总、图表、文件列表、bundle 或提问视觉系统时优先考虑该插件。',
    },
    {
      id: 'knowledge-graph-http',
      name: 'Knowledge Graph HTTP Bridge',
      description: '通过本地 HTTP 桥接查询知识图谱（图数据库），支持实体关系查询、图统计、缺陷知识检索',
      version: '1.0.0',
      enabled: true,
      keywords: [
        'knowledge graph', 'graph', 'kg', '知识图谱', '图谱', '图数据库', '关系',
        '实体', 'entity', 'relation', 'cypher', '查询关系', '关联', '根因',
      ],
      capabilities: ['http'],
      commands: ['query knowledge graph', 'graph stats', 'add graph fact'],
      references: [],
      prompt: '当用户提到知识图谱、图谱、图数据库、实体关系、关联分析、缺陷根因关联时优先考虑该插件。',
    },
    {
      id: 'rag-http-bridge',
      name: 'RAG HTTP Bridge',
      description: '通过本地 HTTP 桥接查询知枢 KnowHub 多模态 RAG 知识库（混合检索+重排序+图谱扩展），支持文档问答与知识检索',
      version: '1.0.0',
      enabled: true,
      keywords: [
        'rag', 'knowledge base', 'knowhub', '知识库', '文档', '制度', '手册',
        '检索', '资料', '问答', '语义', '向量', '检索增强',
      ],
      capabilities: ['http'],
      commands: ['query rag knowledge base', 'ask documents'],
      references: [],
      prompt: '当用户提问制度、手册、文档内容、知识库检索、语义问答，或需要引用内部资料佐证时优先考虑该插件。',
    },
  ];

  constructor(options: { manifestPath?: string; maxTopK?: number } = {}) {
    this.manifestPath = options.manifestPath ?? path.resolve('.kode/plugins.json');
    this.maxTopK = options.maxTopK ?? 3;
  }

  async load(): Promise<void> {
    const external = await this.loadExternalManifests();
    const merged = [...PluginManager.DEFAULT_PLUGINS, ...external];

    const byId = new Map<string, PluginManifest>();
    for (const item of merged) {
      if (!item?.id) continue;
      byId.set(item.id, {
        ...item,
        enabled: item.enabled !== false,
      });
    }

    this.plugins = Array.from(byId.values()).filter((p) => p.enabled !== false);
  }

  getAllPlugins(): PluginManifest[] {
    return [...this.plugins];
  }

  selectRelevantPlugins(userInput: string): SelectedPlugin[] {
    const ranked = this.plugins
      .map((plugin) => {
        const score = this.scorePlugin(userInput, plugin);
        return {
          ...plugin,
          score,
          reason: this.buildReason(userInput, plugin, score),
        };
      })
      .filter((p) => p.score > 0)
      .sort((a, b) => {
        if (b.score !== a.score) return b.score - a.score;
        return a.name.length - b.name.length;
      });

    return ranked.slice(0, this.maxTopK);
  }

  buildPluginPrompt(selected: SelectedPlugin[]): string {
    if (!selected.length) {
      return ['## Plugins', '- none'].join('\n');
    }

    return [
      '## Plugins',
      ...selected.map((p) => {
        return [
          `### Plugin: ${p.name}`,
          `- id: ${p.id}`,
          `- score: ${p.score}`,
          `- reason: ${p.reason}`,
          `- description: ${p.description}`,
          p.capabilities?.length ? `- capabilities: ${p.capabilities.join(', ')}` : '- capabilities: none',
          p.commands?.length ? `- commands: ${p.commands.join(', ')}` : '- commands: none',
          p.prompt ? `- prompt: ${p.prompt}` : '- prompt: none',
        ].join('\n');
      }),
    ].join('\n\n');
  }

  private scorePlugin(userInput: string, plugin: PluginManifest): number {
    const q = this.normalizeText(userInput);
    const name = this.normalizeText(plugin.name);
    const desc = this.normalizeText(plugin.description || '');

    let score = 0;

    if (name && q.includes(name)) score += 20;
    if (desc && q.includes(desc)) score += 8;

    score += this.countHits(q, plugin.keywords) * 6;
    score += this.countHits(q, plugin.commands) * 3;

    for (const cap of plugin.capabilities ?? []) {
      const token = this.normalizeText(cap);
      if (token && q.includes(token)) score += 5;
    }

    const intentMap: Record<string, string[]> = {
      fs: ['文件', '目录', '仓库', '结构', '读取', '分析代码', '源码', 'path', 'file', 'folder'],
      bash: ['命令', '终端', '运行', '执行', 'shell', 'bash', 'script'],
      http: ['网络', '网页', '接口', '请求', 'http', 'api', 'fetch'],
      memory: ['记住', '偏好', '记忆', '保存', '回忆', 'memory'],
      task: ['任务', '拆分', '计划', '子任务', '跟踪', 'todo'],
      custom: [],
    };

    for (const cap of plugin.capabilities ?? []) {
      score += this.countHits(q, intentMap[cap] ?? []) * 2;
    }

    return score;
  }

  private buildReason(userInput: string, plugin: PluginManifest, score: number): string {
    const hits: string[] = [];

    if (this.countHits(userInput, [plugin.name]) > 0) hits.push('命中名称');
    if (this.countHits(userInput, plugin.keywords) > 0) hits.push('命中关键词');
    if (this.countHits(userInput, plugin.commands) > 0) hits.push('命中命令');

    if (!hits.length) {
      const caps = plugin.capabilities?.join(', ') || 'none';
      return `适合处理 ${caps} 类请求`;
    }

    return `${hits.join('、')}，score=${score}`;
  }

  private async loadExternalManifests(): Promise<PluginManifest[]> {
    if (!existsSync(this.manifestPath)) {
      return [];
    }

    try {
      const raw = await readFile(this.manifestPath, 'utf8');
      const parsed = JSON.parse(raw) as unknown;

      if (!Array.isArray(parsed)) return [];

      return parsed
        .filter((item): item is PluginManifest => {
          return !!item && typeof item === 'object' && typeof (item as PluginManifest).id === 'string';
        })
        .map((item) => ({
          ...item,
          enabled: item.enabled !== false,
        }));
    } catch {
      return [];
    }
  }

  private normalizeText(text: string): string {
    return String(text ?? '')
      .toLowerCase()
      .replace(/\s+/g, ' ')
      .trim();
  }

  private countHits(text: string, keywords: string[] = []): number {
    const q = this.normalizeText(text);
    let hits = 0;

    for (const kw of keywords) {
      const n = this.normalizeText(kw);
      if (!n) continue;
      if (q.includes(n)) hits += 1;
    }

    return hits;
  }
}

export type VisionBridgeAction = 'latest' | 'current' | 'summary' | 'bundle' | 'charts' | 'files' | 'ask';

export function getVisionBridgeBaseUrl(): string {
  return (process.env.VISION_BRIDGE_BASE_URL || 'http://127.0.0.1:8765').trim().replace(/\/+$/, '');
}

let __cachedBridgeBase: string | null = null;

export async function resolveVisionBridgeBaseUrl(): Promise<string> {
  if (__cachedBridgeBase) return __cachedBridgeBase;

  const configured = getVisionBridgeBaseUrl();
  const candidates: string[] = [];
  if (configured) candidates.push(configured);

  try {
    const { stdout } = await execFileAsync('ip', ['route', 'show', 'default']);
    const m = stdout.match(/via ([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)/);
    if (m?.[1]) candidates.push(`http://${m[1]}:8765`);
  } catch {
    // ignore
  }

  candidates.push('http://172.29.160.1:8765');

  const fetchFn = (globalThis as any).fetch;
  if (typeof fetchFn !== 'function') return configured;

  for (const base of candidates) {
    try {
      const res = await fetchFn(`${base}/health`, { method: 'GET' });
      if (res.ok) {
        __cachedBridgeBase = base;
        return base;
      }
    } catch {
      // try next candidate
    }
  }

  return configured;
}
let __cachedRagBase: string | null = null;

export async function resolveRagApiBaseUrl(): Promise<string> {
  if (__cachedRagBase) return __cachedRagBase;

  const configured = String(process.env.RAG_API_BASE || '').trim().replace(/\/+$/, '');
  const candidates: string[] = [];
  if (configured) candidates.push(configured);

  try {
    const { stdout } = await execFileAsync('ip', ['route', 'show', 'default']);
    const m = stdout.match(/via ([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)/);
    if (m?.[1]) candidates.push(`http://${m[1]}:8000`);
  } catch {
    // ignore
  }

  candidates.push('http://172.29.160.1:8000');

  const fetchFn = (globalThis as any).fetch;
  if (typeof fetchFn !== 'function') return configured;

  for (const base of candidates) {
    try {
      const res = await fetchFn(`${base}/health`, { method: 'GET' });
      if (res.ok) {
        __cachedRagBase = base;
        return base;
      }
    } catch {
      // try next candidate
    }
  }

  return configured;
}
export async function fetchVisionBridge(
  path: string,
  options: { method?: 'GET' | 'POST'; body?: any } = {}
): Promise<any> {
  const baseUrl = await resolveVisionBridgeBaseUrl();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${cleanPath}`;
  const method = options.method || 'GET';

  const fetchFn = (globalThis as any).fetch;
  if (typeof fetchFn !== 'function') {
    throw new Error('当前运行环境没有 fetch，无法访问 vision bridge；请升级到 Node.js 18+。');
  }

  const res = await fetchFn(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
    },
    body: method === 'GET' ? undefined : JSON.stringify(options.body ?? {}),
  });

  const text = await res.text();

  if (!res.ok) {
    throw new Error(`Vision bridge 请求失败：${method} ${url} -> ${res.status} ${text}`);
  }

  try {
    return JSON.parse(text);
  } catch {
    return { raw: text };
  }
}

function extractRunIdFromText(text: string): string | undefined {
  const raw = String(text ?? '');

  const patterns = [
    /(?:runId|run_id|run)\s*[:=]?\s*([0-9]{4}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2})/i,
    /([0-9]{4}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2}[_-][0-9]{2})/,
    /([0-9]{8}[_-][0-9]{6})/,
  ];

  for (const re of patterns) {
    const m = raw.match(re);
    if (m?.[1]) return m[1];
  }

  return undefined;
}

function extractRunIdFromLatestResult(data: any): string | undefined {
  const candidates = [
    data?.latest_run_id,
    data?.runId,
    data?.run_id,
    data?.latestRunId,
    data?.data?.latest_run_id,
    data?.data?.runId,
    data?.data?.run_id,
  ];

  for (const item of candidates) {
    if (typeof item === 'string' && item.trim()) return item.trim();
  }

  try {
    return extractRunIdFromText(JSON.stringify(data ?? {}));
  } catch {
    return undefined;
  }
}

export function detectVisionBridgeAction(text: string): VisionBridgeAction {
  const q = normalizeText(text);

  if (
    q.includes('ask') ||
    q.includes('提问') ||
    q.includes('请问') ||
    q.includes('问一下') ||
    q.includes('询问') ||
    q.includes('帮我问')
  ) {
    return 'ask';
  }

  if (
    q.includes('summary') ||
    q.includes('汇总') ||
    q.includes('总览') ||
    q.includes('分析报告') ||
    q.includes('报告') ||
    q.includes('总结')
  ) {
    return 'summary';
  }

  if (q.includes('bundle') || q.includes('打包')) {
    return 'bundle';
  }

  if (
    q.includes('charts') ||
    q.includes('图表') ||
    q.includes('统计图') ||
    q.includes('曲线')
  ) {
    return 'charts';
  }

  if (
    q.includes('files') ||
    q.includes('文件列表') ||
    q.includes('关键文件') ||
    q.includes('文件路径') ||
    q.includes('路径')
  ) {
    return 'files';
  }

  if (
    q.includes('current') ||
    q.includes('当前') ||
    q.includes('本次') ||
    q.includes('这次') ||
    q.includes('当前结果')
  ) {
    return 'current';
  }

  return 'latest';
}

const SKILL_KEYWORDS: Record<string, string[]> = {
  'repo-inspector': [
    '仓库',
    '项目结构',
    '目录',
    '入口文件',
    '分析仓库',
    '分析项目',
    '找入口',
    '总结代码',
    '代码结构',
    '模块',
    '依赖',
    'repo',
    'project',
    'structure',
    'scan',
    'inspect',
  ],
  'file-reader': [
    '读取文件',
    '查看文件',
    '总结文件',
    '分析文件',
    '单个文件',
    'file',
    'read',
    'summarize',
    'summary',
    'runtime.ts',
  ],
};

const DEFAULT_TOP_K = 2;

const ALLOWED_SHELL_BINARIES = new Set([
  'ls',
  'pwd',
  'cat',
  'find',
  'git',
  'npm',
  'node',
  'python',
  'python3',
  'ts-node',
  'bash',
  'sh',
]);

function normalizeText(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function countKeywordHits(text: string, keywords: string[]): number {
  const q = normalizeText(text);
  let hits = 0;

  for (const kw of keywords) {
    const n = normalizeText(kw);
    if (!n) continue;
    if (q.includes(n)) hits += 1;
  }

  return hits;
}

function scoreSkill(userInput: string, skill: SkillMeta): number {
  const q = normalizeText(userInput);
  const name = normalizeText(skill.name);
  const desc = normalizeText(skill.description || '');

  let score = 0;

  if (q.includes(name)) score += 20;
  if (desc && q.includes(desc)) score += 8;

  if (skill.tags?.length) {
    score += countKeywordHits(q, skill.tags) * 4;
  }

  if (skill.whenToUse?.length) {
    score += countKeywordHits(q, skill.whenToUse) * 6;
  }

  const keywords = SKILL_KEYWORDS[skill.name] ?? [];
  score += countKeywordHits(q, keywords) * 2;

  return score;
}

export function debugSkillRanking(userInput: string, skills: SkillMeta[]): void {
  const ranked = skills
    .map((skill) => ({
      skill,
      score: scoreSkill(userInput, skill),
    }))
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      return a.skill.name.length - b.skill.name.length;
    });

  console.log('[Skill Ranking]');
  for (const item of ranked) {
    console.log(`- ${item.skill.name}: ${item.score}`);
  }
}

export function selectRelevantSkills(userInput: string, skills: SkillMeta[]): SkillMeta[] {
  const ranked = skills
    .map((skill) => ({
      skill,
      score: scoreSkill(userInput, skill),
    }))
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      return a.skill.name.length - b.skill.name.length;
    });

  const positive = ranked.filter((x) => x.score > 0);

  if (positive.length === 0) {
    return skills;
  }

  return positive.slice(0, DEFAULT_TOP_K).map((x) => x.skill);
}

function buildListBlock(title: string, items: string[]): string {
  if (!items.length) return `${title}\n- none`;
  return `${title}\n${items.map((x) => `- ${x}`).join('\n')}`;
}

export function buildSkillsPrompt(skills: {
  name: string;
  description: string;
  references: string[];
  scripts: string[];
  assets: string[];
}[]): string {
  if (!skills.length) {
    return ['## Skills', 'none'].join('\n');
  }

  return skills
    .map((s) => {
      return [
        `## Skill: ${s.name}`,
        `Description: ${s.description || 'none'}`,
        buildListBlock('References:', s.references),
        buildListBlock('Scripts:', s.scripts),
        buildListBlock('Assets:', s.assets),
      ].join('\n');
    })
    .join('\n\n');
}

export function buildPluginExecutionPrompt(results: PluginExecutionResult[]): string {
  if (!results.length) {
    return ['## Plugin Executions', '- none'].join('\n');
  }

  return [
    '## Plugin Executions',
    ...results.map((r) => {
      return [
        `### Plugin: ${r.pluginName}`,
        `- id: ${r.pluginId}`,
        `- status: ${r.status}`,
        `- output: ${r.output || 'none'}`,
      ].join('\n');
    }),
  ].join('\n\n');
}

function isLikelyPathToken(token: string): boolean {
  return /[\\/]/.test(token) || /^[.]{1,2}[\\/]/.test(token) || /\.[a-zA-Z0-9]+$/.test(token);
}

function extractPathHint(input: string): string | undefined {
  const text = String(input ?? '');

  const patterns = [
    /(?:^|[\s"'`])((?:\.{1,2}[\\/]|\/)[^\s"'`<>|]+(?:\.[a-zA-Z0-9]+)?)/,
    /(?:^|[\s"'`])([A-Za-z]:[\\/][^\s"'`<>|]+)/,
    /(?:^|[\s"'`])([A-Za-z0-9._-]+(?:[\\/][A-Za-z0-9._-]+)+(?:\.[a-zA-Z0-9]+)?)/,
  ];

  for (const pattern of patterns) {
    const match = text.match(pattern);
    if (match?.[1]) return match[1];
  }

  const tokens = text
    .split(/\s+/g)
    .map((x) => x.replace(/^["'`]+|["'`]+$/g, ''))
    .filter(Boolean);

  return tokens.find((t) => isLikelyPathToken(t));
}

function safeResolveWorkspacePath(workspaceRoot: string, targetPath: string): string | null {
  const root = path.resolve(workspaceRoot);
  const resolved = path.resolve(root, targetPath);

  const rootPrefix = root.endsWith(path.sep) ? root : `${root}${path.sep}`;
  if (resolved === root || resolved.startsWith(rootPrefix)) {
    return resolved;
  }

  return null;
}

async function readTextFilePreview(filePath: string, maxLines = 80, maxChars = 5000): Promise<string> {
  const content = await readFile(filePath, 'utf8');
  const lines = content.split(/\r?\n/);
  const preview = lines.slice(0, maxLines).join('\n');

  if (preview.length <= maxChars) return preview;
  return `${preview.slice(0, maxChars)}\n...[已截断]`;
}

async function listDirectoryPreview(dirPath: string, maxEntries = 40): Promise<string> {
  const entries = await readdir(dirPath, { withFileTypes: true });

  const rendered = entries.slice(0, maxEntries).map((entry) => {
    const type = entry.isDirectory() ? 'dir ' : entry.isFile() ? 'file' : 'other';
    return `- ${type} ${entry.name}`;
  });

  const extra = entries.length > maxEntries ? `\n... 另外还有 ${entries.length - maxEntries} 项` : '';
  return rendered.length ? rendered.join('\n') + extra : '- empty';
}

function extractShellCommand(input: string): string | undefined {
  const text = String(input ?? '');

  const fenced = text.match(/```(?:bash|sh|shell|zsh|cmd|powershell)?\s*([\s\S]*?)```/i);
  if (fenced?.[1]) {
    const lines = fenced[1]
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean);
    if (lines.length) return lines[0];
  }

  const patterns = [
    /(?:^|[\s"'`])(?:执行|运行|run|execute|命令)\s*[:：]?\s*([^\r\n]+)/i,
    /(?:^|[\s"'`])(?:bash|shell)\s*[:：]?\s*([^\r\n]+)/i,
  ];

  for (const pattern of patterns) {
    const match = text.match(pattern);
    if (match?.[1]) {
      const candidate = match[1].trim().replace(/^["'`]+|["'`]+$/g, '');
      if (candidate) return candidate;
    }
  }

  return undefined;
}

function splitCommandLine(command: string): string[] {
  const parts: string[] = [];
  let current = '';
  let quote: '"' | "'" | null = null;
  let escaped = false;

  for (const ch of command.trim()) {
    if (escaped) {
      current += ch;
      escaped = false;
      continue;
    }

    if (ch === '\\') {
      escaped = true;
      continue;
    }

    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }

    if (/\s/.test(ch)) {
      if (current) {
        parts.push(current);
        current = '';
      }
      continue;
    }

    current += ch;
  }

  if (current) parts.push(current);
  return parts;
}

function isAllowedShellBinary(bin: string): boolean {
  return ALLOWED_SHELL_BINARIES.has(bin);
}

export async function emitSafeHook(
  hookManager: HookManager,
  event: string,
  message: string,
  payload: Record<string, unknown>
): Promise<void> {
  try {
    await hookManager.emit(event, message, payload);
  } catch {
    // 审计日志失败不影响主流程
  }
}

export async function runSelectedPlugins(params: {
  userInput: string;
  selectedPlugins: SelectedPlugin[];
  taskManager: TaskManager;
  memoryManager: MemoryManager;
  askYesNo: (question: string) => Promise<boolean>;
  hookManager: HookManager;
  workspaceRoot?: string;
}): Promise<PluginExecutionResult[]> {
  const {
    userInput,
    selectedPlugins,
    taskManager,
    memoryManager,
    askYesNo,
    hookManager,
    workspaceRoot,
  } = params;

  const root = path.resolve(workspaceRoot ?? process.cwd());
  const q = normalizeText(userInput);
  const results: PluginExecutionResult[] = [];

  for (const plugin of selectedPlugins) {
    const pluginStartedAt = performance.now();

    await emitSafeHook(hookManager, 'plugin_execution_started', 'plugin execution started', {
      pluginId: plugin.id,
      pluginName: plugin.name,
      score: plugin.score,
      reason: plugin.reason,
      userInput,
    });

    // 1) filesystem-ops：真实读目录 / 读文件
    if (plugin.id === 'filesystem-ops') {
      const fsIntent = /文件|目录|仓库|结构|读取|列出|查看|tree|repo|project|path|file|folder|源码|根目录/.test(q);
      const pathHint = extractPathHint(userInput);

      if (!fsIntent && !pathHint) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显文件/目录意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no filesystem intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const target = pathHint ?? '.';
      const resolved = safeResolveWorkspacePath(root, target);

      if (!resolved) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `路径越界，已阻止访问：${target}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_blocked', 'plugin execution blocked', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          target,
          reason: 'path traversal blocked',
          elapsedMs,
          userInput,
        });

        continue;
      }

      try {
        const st = await stat(resolved);

        if (st.isDirectory()) {
          const preview = await listDirectoryPreview(resolved, 40);
          const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
          const result: PluginExecutionResult = {
            pluginId: plugin.id,
            pluginName: plugin.name,
            status: 'done',
            output: [
              `目录：${path.relative(root, resolved) || '.'}`,
              '',
              preview,
            ].join('\n'),
          };
          results.push(result);

          await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
            pluginId: plugin.id,
            pluginName: plugin.name,
            kind: 'directory',
            target: path.relative(root, resolved) || '.',
            elapsedMs,
            userInput,
          });

          continue;
        }

        if (st.isFile()) {
          const preview = await readTextFilePreview(resolved, 80, 5000);
          const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
          const result: PluginExecutionResult = {
            pluginId: plugin.id,
            pluginName: plugin.name,
            status: 'done',
            output: [
              `文件：${path.relative(root, resolved)}`,
              '',
              preview || 'empty',
            ].join('\n'),
          };
          results.push(result);

          await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
            pluginId: plugin.id,
            pluginName: plugin.name,
            kind: 'file',
            target: path.relative(root, resolved),
            elapsedMs,
            userInput,
          });

          continue;
        }

        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `目标不是普通文件或目录：${target}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_blocked', 'plugin execution blocked', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          target,
          reason: 'target is not file or directory',
          elapsedMs,
          userInput,
        });
      } catch (error) {
        const errorText = error instanceof Error ? error.message : String(error);
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `读取失败：${errorText}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_error', 'plugin execution error', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          error: errorText,
          target,
          elapsedMs,
          userInput,
        });
      }

      continue;
    }

    // 2) memory-store：真实回显最近记忆
    if (plugin.id === 'memory-store') {
      const memoryIntent = /记住|偏好|记忆|保存|回忆|memory|preference|fact/.test(q);

      if (!memoryIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显记忆意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no memory intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const recent = memoryManager.getRecentMemories(5);

      const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
      const result: PluginExecutionResult = {
        pluginId: plugin.id,
        pluginName: plugin.name,
        status: 'done',
        output: [
          '识别到记忆意图，最近记忆如下：',
          recent.length ? recent.map((x) => `- ${x}`).join('\n') : '- none',
        ].join('\n'),
      };
      results.push(result);

      await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
        pluginId: plugin.id,
        pluginName: plugin.name,
        kind: 'memory',
        recentCount: recent.length,
        elapsedMs,
        userInput,
      });

      continue;
    }

    // 3) task-tracker：真实读取当前活跃任务
    if (plugin.id === 'task-tracker') {
      const taskIntent = /任务|拆分|计划|子任务|跟踪|todo|分解|步骤|进度/.test(q);

      if (!taskIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显任务拆分/跟踪意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no task intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const activeTask = taskManager.getActiveTask();

      if (!activeTask) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'done',
          output: '识别到任务意图，但当前没有活跃任务。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          kind: 'task',
          hasActiveTask: false,
          elapsedMs,
          userInput,
        });

        continue;
      }

      const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
      const result: PluginExecutionResult = {
        pluginId: plugin.id,
        pluginName: plugin.name,
        status: 'done',
        output: [
          '当前活跃任务：',
          `- id: ${activeTask.id}`,
          `- title: ${activeTask.title}`,
          `- status: ${activeTask.status}`,
          `- priority: ${activeTask.priority ?? 'normal'}`,
        ].join('\n'),
      };
      results.push(result);

      await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
        pluginId: plugin.id,
        pluginName: plugin.name,
        kind: 'task',
        hasActiveTask: true,
        taskId: activeTask.id,
        elapsedMs,
        userInput,
      });

      continue;
    }

    // 4) shell-ops：审批后真实执行
    // 4.5) knowledge-graph-http：查询本地知识图谱（图数据库）服务
    if (plugin.id === 'knowledge-graph-http') {
      const kgIntent =
        /知识图谱|图谱|图数据库|knowledge|graph|kg|关系|实体|关联|根因|neo4j|cypher/i.test(q);

      if (!kgIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显知识图谱意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no kg intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      try {
        const kgData = await fetchVisionBridge('/kg/query', {
          method: 'POST',
          body: { question: userInput, top_n: 30 },
        });

        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'done',
          output: JSON.stringify(kgData, null, 2),
        });

        await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          kind: 'kg-http',
          elapsedMs,
          userInput,
        });

        continue;
      } catch (err) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `知识图谱服务不可用：${err instanceof Error ? err.message : String(err)}`,
        });

        await emitSafeHook(hookManager, 'plugin_execution_failed', 'plugin execution failed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          error: err instanceof Error ? err.message : String(err),
          elapsedMs,
          userInput,
        });

        continue;
      }
    }
    // 4.4) rag-http-bridge：查询知枢 KnowHub RAG 知识库
    if (plugin.id === 'rag-http-bridge') {
      const ragIntent =
        /知识库|文档|制度|手册|检索|资料|问答|语义|knowhub|rag|向量/i.test(q);

      if (!ragIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显知识库检索意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no rag intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      try {
        const ragBase = await resolveRagApiBaseUrl();
        if (!ragBase) {
          throw new Error('未找到可用的 RAG 服务地址（请确认 8000 端口服务已启动）');
        }

        const fetchFn = (globalThis as any).fetch;
        if (typeof fetchFn !== 'function') {
          throw new Error('当前运行环境没有 fetch，请升级到 Node.js 18+');
        }

        const res = await fetchFn(`${ragBase}/rag/ask`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: userInput, top_k: 5 }),
        });
        const ragText = await res.text();
        if (!res.ok) {
          throw new Error(`RAG 请求失败：${res.status} ${ragText.slice(0, 300)}`);
        }
        let ragData: any;
        try {
          ragData = JSON.parse(ragText);
        } catch {
          ragData = { raw: ragText };
        }

        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'done',
          output: JSON.stringify(ragData, null, 2),
        });

        await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          kind: 'rag-http',
          ragBase,
          elapsedMs,
          userInput,
        });

        continue;
      } catch (err) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `RAG 知识库服务不可用：${err instanceof Error ? err.message : String(err)}`,
        });

        await emitSafeHook(hookManager, 'plugin_execution_failed', 'plugin execution failed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          error: err instanceof Error ? err.message : String(err),
          elapsedMs,
          userInput,
        });

        continue;
      }
    }
    if (plugin.id === 'shell-ops') {
      const shellIntent = /命令|终端|运行|执行|bash|shell|script|脚本|npm run|pnpm run|yarn run/.test(q);

      if (!shellIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显 shell 意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no shell intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const shellCommand = extractShellCommand(userInput);

      if (!shellCommand) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: '检测到 shell 意图，但没有识别到具体命令。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_blocked', 'plugin execution blocked', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no shell command extracted',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const parts = splitCommandLine(shellCommand);
      const bin = parts[0];
      const args = parts.slice(1);

      if (!bin || !isAllowedShellBinary(bin)) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `命令不在允许列表中，已阻止执行：${shellCommand}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_blocked', 'plugin execution blocked', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          command: shellCommand,
          binary: bin ?? '',
          reason: 'binary not allowed',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const approved = await askYesNo(
        `检测到 shell 命令：${shellCommand}\n是否允许执行？[y/N] `
      );

      if (!approved) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'needs-approval',
          output: `用户未授权执行：${shellCommand}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_needs_approval', 'plugin execution needs approval', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          command: shellCommand,
          binary: bin,
          elapsedMs,
          userInput,
        });

        continue;
      }

      try {
        const result = await execFileAsync(bin, args, {
          cwd: root,
          env: process.env,
          maxBuffer: 1024 * 1024,
          windowsHide: true,
        });

        const stdout = (result.stdout || '').trim();
        const stderr = (result.stderr || '').trim();

        const outputText = [
          `已执行：${shellCommand}`,
          stdout ? `stdout:\n${stdout}` : 'stdout: none',
          stderr ? `stderr:\n${stderr}` : 'stderr: none',
        ].join('\n\n');

        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'done',
          output: outputText,
        });

        await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          kind: 'shell',
          command: shellCommand,
          binary: bin,
          args,
          stdoutLength: stdout.length,
          stderrLength: stderr.length,
          elapsedMs,
          userInput,
        });
      } catch (error) {
        const err = error as {
          message?: string;
          stdout?: string;
          stderr?: string;
        };

        const stdout = String(err.stdout ?? '').trim();
        const stderr = String(err.stderr ?? '').trim();
        const errorText = err.message || 'unknown error';
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

        results.push({
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: [
            `执行失败：${shellCommand}`,
            errorText ? `error: ${errorText}` : 'error: unknown',
            stdout ? `stdout:\n${stdout}` : 'stdout: none',
            stderr ? `stderr:\n${stderr}` : 'stderr: none',
          ].join('\n\n'),
        });

        await emitSafeHook(hookManager, 'plugin_execution_error', 'plugin execution error', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          command: shellCommand,
          binary: bin,
          error: errorText,
          stdoutLength: stdout.length,
          stderrLength: stderr.length,
          elapsedMs,
          userInput,
        });
      }

      continue;
    }

    // 5) vision-http-bridge：读取本地 HTTP 视觉桥接服务
    if (plugin.id === 'vision-http-bridge') {
      const visionIntent =
        /视觉|vision|visual|缺陷|ok|ng|误判|roi|最新|latest|current|summary|bundle|charts|files|分析报告|图表|文件|结果/.test(q);

      if (!visionIntent) {
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '本轮没有明显视觉桥接意图，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'no vision intent',
          elapsedMs,
          userInput,
        });

        continue;
      }

      const action = detectVisionBridgeAction(userInput);
      const runIdFromText = extractRunIdFromText(userInput);

      try {
        const lines: string[] = [];
        let resolvedRunId = runIdFromText;

        if (action === 'latest') {
          const latest = await fetchVisionBridge('/latest');
          lines.push('【/latest 返回】');
          lines.push(JSON.stringify(latest, null, 2));

          const latestRunId = extractRunIdFromLatestResult(latest);
          if (latestRunId) {
            lines.push('');
            lines.push(`提取到 runId: ${latestRunId}`);
          }

          const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

          results.push({
            pluginId: plugin.id,
            pluginName: plugin.name,
            status: 'done',
            output: lines.join('\n'),
          });

          await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
            pluginId: plugin.id,
            pluginName: plugin.name,
            kind: 'vision-http',
            action,
            runId: latestRunId ?? null,
            elapsedMs,
            userInput,
          });

          continue;
        }

        if (
          action === 'current' ||
          action === 'summary' ||
          action === 'bundle' ||
          action === 'charts' ||
          action === 'files'
        ) {
          if (!resolvedRunId) {
            const latest = await fetchVisionBridge('/latest');
            const latestRunId = extractRunIdFromLatestResult(latest);

            lines.push('【未从输入中识别到 runId，先读取 /latest】');
            lines.push(JSON.stringify(latest, null, 2));

            resolvedRunId = latestRunId;

            if (!resolvedRunId) {
              throw new Error('无法从 /latest 结果中提取 runId，请手动在问题里带上 runId。');
            }
          }

          const endpointMap: Record<'current' | 'summary' | 'bundle' | 'charts' | 'files', string> = {
            current: 'current',
            summary: 'summary',
            bundle: 'bundle',
            charts: 'charts',
            files: 'files',
          };

          const endpoint = `/run/${encodeURIComponent(resolvedRunId)}/${endpointMap[action as 'current' | 'summary' | 'bundle' | 'charts' | 'files']}`;
          const data = await fetchVisionBridge(endpoint);

          lines.push(`【runId: ${resolvedRunId}】`);
          lines.push(`【endpoint: ${endpoint}】`);
          lines.push(JSON.stringify(data, null, 2));

          const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

          results.push({
            pluginId: plugin.id,
            pluginName: plugin.name,
            status: 'done',
            output: lines.join('\n'),
          });

          await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
            pluginId: plugin.id,
            pluginName: plugin.name,
            kind: 'vision-http',
            action,
            runId: resolvedRunId,
            endpoint,
            elapsedMs,
            userInput,
          });

          continue;
        }

        if (action === 'ask') {
          const payload = {
            question: userInput.trim(),
            runId: runIdFromText || undefined,
            topN: 20,
          };

          const data = await fetchVisionBridge('/ask', {
            method: 'POST',
            body: payload,
          });

          lines.push('【/ask 返回】');
          lines.push(JSON.stringify(data, null, 2));

          const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));

          results.push({
            pluginId: plugin.id,
            pluginName: plugin.name,
            status: 'done',
            output: lines.join('\n'),
          });

          await emitSafeHook(hookManager, 'plugin_execution_completed', 'plugin execution completed', {
            pluginId: plugin.id,
            pluginName: plugin.name,
            kind: 'vision-http',
            action,
            runId: runIdFromText ?? null,
            elapsedMs,
            userInput,
          });

          continue;
        }

        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'skipped',
          output: '未识别到可执行的 vision bridge 动作，因此跳过。',
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          reason: 'unrecognized vision action',
          elapsedMs,
          userInput,
        });
      } catch (error) {
        const errorText = error instanceof Error ? error.message : String(error);
        const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
        const result: PluginExecutionResult = {
          pluginId: plugin.id,
          pluginName: plugin.name,
          status: 'blocked',
          output: `vision bridge 调用失败：${errorText}`,
        };
        results.push(result);

        await emitSafeHook(hookManager, 'plugin_execution_error', 'plugin execution error', {
          pluginId: plugin.id,
          pluginName: plugin.name,
          error: errorText,
          action,
          runId: runIdFromText ?? null,
          elapsedMs,
          userInput,
        });
      }

      continue;
    }

    const elapsedMs = Number((performance.now() - pluginStartedAt).toFixed(2));
    const result: PluginExecutionResult = {
      pluginId: plugin.id,
      pluginName: plugin.name,
      status: 'skipped',
      output: '未配置具体执行器，已跳过。',
    };
    results.push(result);

    await emitSafeHook(hookManager, 'plugin_execution_skipped', 'plugin execution skipped', {
      pluginId: plugin.id,
      pluginName: plugin.name,
      reason: 'no handler',
      elapsedMs,
      userInput,
    });
  }

  return results;
}

export async function loadSkillBundles(
  skillsManager: SkillsManager,
  metas: SkillMeta[]
): Promise<{
  name: string;
  description: string;
  references: string[];
  scripts: string[];
  assets: string[];
}[]> {
  return Promise.all(
    metas.map(async (skill) => {
      const full = await skillsManager.loadSkillContent(skill.name);
      return {
        name: skill.name,
        description: skill.description,
        references: full?.references ?? [],
        scripts: full?.scripts ?? [],
        assets: full?.assets ?? [],
      };
    })
  );
}

export function buildSharedPrompts(params: {
  contextPrompt: string;
  memoryPrompt: string;
  taskPrompt: string;
  subtaskPrompt: string;
  auditPrompt: string;
  permissionPrompt: string;
  skillsPrompt: string;
  pluginExecutionPrompt: string;
}): SharedPromptBundle {
  return {
    contextPrompt: [params.contextPrompt, params.taskPrompt, params.subtaskPrompt].join('\n\n'),
    memoryPrompt: params.memoryPrompt,
    auditPrompt: params.auditPrompt,
    permissionPrompt: params.permissionPrompt,
    skillsPrompt: params.skillsPrompt,
    pluginExecutionPrompt: params.pluginExecutionPrompt,
  };
}

export function compactText(text: string, maxChars: number): string {
  const clean = String(text ?? '').replace(/\r\n/g, '\n').trim();
  if (clean.length <= maxChars) return clean;
  return `${clean.slice(0, maxChars)}\n...[已压缩]`;
}

export function compactSharedPrompts(shared: SharedPromptBundle): SharedPromptBundle {
  return {
    contextPrompt: compactText(shared.contextPrompt, 1200),
    memoryPrompt: compactText(shared.memoryPrompt, 900),
    auditPrompt: compactText(shared.auditPrompt, 900),
    permissionPrompt: compactText(shared.permissionPrompt, 900),
    skillsPrompt: compactText(shared.skillsPrompt, 1200),
    pluginExecutionPrompt: compactText(shared.pluginExecutionPrompt, 900),
  };
}

export function mergeSubtaskResults(items: { title: string; output: string; status: string }[]): string {
  if (!items.length) return 'none';

  return [
    '# 子任务合并结果',
    ...items.map((item, index) => {
      return [
        `## ${index + 1}. ${item.title}`,
        `- status: ${item.status}`,
        '',
        item.output || 'none',
      ].join('\n');
    }),
  ].join('\n\n');
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function runOrchestratorWithRecovery(params: {
  orchestrator: MultiAgentOrchestrator;
  recoveryManager: RecoveryManager;
  userInput: string;
  shared: SharedPromptBundle;
  label: string;
  hookManager: HookManager;
}): Promise<OrchestrationRunResult> {
  const { orchestrator, recoveryManager, userInput, label, hookManager } = params;

  let currentShared = params.shared;
  let lastError: unknown;

  const maxAttempts = recoveryManager.getMaxAttempts();

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const attemptStartedAt = performance.now();

    try {
      if (attempt > 1) {
        console.log(`[Recovery] ${label} | retry ${attempt}/${maxAttempts}`);
      }

      const result = await orchestrator.run(userInput, currentShared);

      if (attempt > 1) {
        await emitSafeHook(hookManager, 'recovery_success', 'recovery success', {
          label,
          attempt,
          elapsedMs: Number((performance.now() - attemptStartedAt).toFixed(2)),
        });
      }

      return result;
    } catch (error) {
      lastError = error;

      const decision = recoveryManager.decide(error);
      const elapsedMs = Number((performance.now() - attemptStartedAt).toFixed(2));

      console.log(
        `[Recovery] ${label} | kind=${decision.kind} | reason=${decision.reason}${
          decision.match ? ` | match=${decision.match}` : ''
        }`
      );

      await emitSafeHook(hookManager, 'recovery_decided', 'recovery decided', {
        label,
        attempt,
        kind: decision.kind,
        reason: decision.reason,
        match: decision.match ?? null,
        elapsedMs,
      });

      if (decision.kind === 'fail') {
        await emitSafeHook(hookManager, 'recovery_exhausted', 'recovery exhausted', {
          label,
          attempt,
          kind: decision.kind,
          elapsedMs,
        });
        break;
      }

      if (!recoveryManager.canRetry(decision.kind, attempt)) {
        console.log(`[Recovery] ${label} | budget exhausted for ${decision.kind}`);
        await emitSafeHook(hookManager, 'recovery_exhausted', 'recovery exhausted', {
          label,
          attempt,
          kind: decision.kind,
          elapsedMs,
        });
        break;
      }

      if (decision.kind === 'compact') {
        currentShared = compactSharedPrompts(currentShared);
      }

      if (decision.kind === 'backoff') {
        const delay = recoveryManager.getBackoffDelayMs(attempt);
        console.log(`[Recovery] ${label} | backoff ${delay}ms`);

        await emitSafeHook(hookManager, 'recovery_retry', 'recovery retry', {
          label,
          attempt,
          kind: decision.kind,
          delayMs: delay,
          elapsedMs,
        });

        await sleep(delay);
      } else {
        await emitSafeHook(hookManager, 'recovery_retry', 'recovery retry', {
          label,
          attempt,
          kind: decision.kind,
          elapsedMs,
        });
      }

      if (decision.kind === 'continue') {
        currentShared = {
          ...currentShared,
          contextPrompt: [
            currentShared.contextPrompt,
            '## Recovery Note',
            '上一次输出中断，请从断点继续，不要重复已经完成的内容。',
          ].join('\n\n'),
        };
      }
    }
  }

  if (lastError instanceof Error) throw lastError;
  throw new Error(String(lastError ?? 'unknown error'));
}

async function main() {
  console.log('Agent 已启动。');

  const skillsManager = new SkillsManager();
  const allSkills = await skillsManager.getSkillsMetadata();

  const contextManager = new ContextManager('./.kode/context.json', {
    maxTurns: 8,
    maxSummaryChars: 3000,
    maxFacts: 12,
  });
  await contextManager.load();

  const hookManager = new HookManager({
    logFilePath: './.kode/hooks-audit.json',
    maxEntries: 300,
  });
  await hookManager.load();
  await hookManager.emit('session_start', 'session started');

  const permissionManager = new PermissionManager({
    maxRecords: 20,
  });

  const memoryManager = new MemoryManager({
    logFilePath: './.kode/memory.json',
    maxItems: 200,
  });
  await memoryManager.load();
  await memoryManager.save();

  const taskManager = new TaskManager({
    logFilePath: './.kode/tasks.json',
    maxItems: 200,
  });
  await taskManager.load();
  await taskManager.save();

  const subtaskManager = new SubtaskManager({
    logFilePath: './.kode/subtasks.json',
    maxItems: 300,
  });
  await subtaskManager.load();
  await subtaskManager.save();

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
  await pluginManager.load();

  const rl = readline.createInterface({ input, output });

  const askYesNo = async (question: string): Promise<boolean> => {
    const answer = (await rl.question(question)).trim().toLowerCase();
    return ['y', 'yes', 'ok', 'true', '1', '是', '允许'].includes(answer);
  };

  const orchestrator = new MultiAgentOrchestrator({
    hookManager,
    permissionManager,
    askYesNo,
    storePath: './.kode',
  });

  console.log(`已加载 skills: ${allSkills.length}`);
  console.log(
    `skills 列表: ${allSkills.length ? allSkills.map((s) => s.name).join(', ') : 'none'}`
  );

  console.log(`已加载 plugins: ${pluginManager.getAllPlugins().length}`);
  console.log(
    `plugins 列表: ${
      pluginManager.getAllPlugins().length
        ? pluginManager.getAllPlugins().map((p) => p.name).join(', ')
        : 'none'
    }`
  );
  console.log(`vision bridge base url: ${getVisionBridgeBaseUrl()}`);

  console.log('输入 exit 退出。');
  console.log('你可以测试：');
  console.log('1) 请列出当前仓库根目录的主要目录和文件');
  console.log('2) 读取 examples/shared/runtime.ts 并总结它的职责');
  console.log('3) 请把“用户偏好：中文回答、先结论后步骤”保存到 memory');
  console.log('4) 请告诉我你记住了哪些偏好');
  console.log('5) 如果有可用 skill，请先告诉我你发现了哪些 skill');
  console.log('6) 请同时总结 runtime.ts 并分析仓库结构');
  console.log('7) 请执行 npm run dev');

  let currentWorkflowStartedAt = 0;
  let currentWorkflowTaskId = '';
  let currentWorkflowInput = '';

  try {
    while (true) {
      const userInput = (await rl.question('你 > ')).trim();

      if (!userInput) continue;

      if (userInput.toLowerCase() === 'exit') {
        await hookManager.emit('session_end', 'session ended');
        break;
      }

      currentWorkflowInput = userInput;
      currentWorkflowStartedAt = performance.now();
      currentWorkflowTaskId = '';

      const task = taskManager.createTask({
        sourceInput: userInput,
        title: userInput.length > 28 ? `${userInput.slice(0, 28)}...` : userInput,
        description: userInput,
        priority: 'normal',
      });
      await taskManager.save();

      await hookManager.emit('task_created', 'task created', {
        taskId: task.id,
        title: task.title,
        status: task.status,
        priority: task.priority,
        tags: task.tags,
      });

      taskManager.startTask(task.id);
      await taskManager.save();

      currentWorkflowTaskId = task.id;

      await hookManager.emit('task_started', 'task started', {
        taskId: task.id,
        title: task.title,
        status: 'running',
      });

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

      debugSkillRanking(userInput, allSkills);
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
        plugins: selectedPlugins.map((p) => ({
          id: p.id,
          name: p.name,
          score: p.score,
          reason: p.reason,
        })),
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

      console.log('');
      console.log(
        `[Skill Selection] 本轮选中的 skills: ${
          skillBundles.length ? skillBundles.map((s) => s.name).join(', ') : 'none'
        }`
      );
      console.log(`[Context State] activeGoal: ${contextManager.getState().activeGoal || 'none'}`);
      console.log(
        `[Context State] facts: ${
          contextManager.getState().facts.length ? contextManager.getState().facts.join(' | ') : 'none'
        }`
      );
      console.log('[Memory Prompt]');
      console.log(memoryPrompt);
      console.log('[Task Prompt]');
      console.log(taskPrompt);
      console.log('[Subtask Prompt]');
      console.log(subtaskPrompt);
      console.log('[Hooks Audit Prompt]');
      console.log(auditPrompt);
      console.log('[Permissions Prompt]');
      console.log(permissionPrompt);
      console.log('[Skill Prompt]');
      console.log(skillsPrompt);
      console.log('[Plugin Selection]');
      console.log(
        selectedPlugins.length
          ? selectedPlugins.map((p) => `${p.name}(${p.score})`).join(', ')
          : 'none'
      );
      console.log('[Plugin Prompt]');
      console.log(pluginPrompt);
      console.log('[Plugin Execution Prompt]');
      console.log(pluginExecutionPrompt);
      console.log('');

      const subtasks = subtaskManager.createFromTask(task.id, userInput);
      await subtaskManager.save();

      for (const subtask of subtasks) {
        await hookManager.emit('subtask_created', 'subtask created', {
          taskId: task.id,
          subtaskId: subtask.id,
          title: subtask.title,
          description: subtask.description,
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
          const subtaskStartedAt = performance.now();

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
            const subtaskElapsedMs = Number((performance.now() - subtaskStartedAt).toFixed(2));

            subtaskManager.complete(subtask.id, output);
            await subtaskManager.save();

            await hookManager.emit('subtask_completed', 'subtask completed', {
              taskId: task.id,
              subtaskId: subtask.id,
              title: subtask.title,
              elapsedMs: subtaskElapsedMs,
            });

            return {
              title: subtask.title,
              output,
              status: 'done',
            };
          } catch (error) {
            const errorText = error instanceof Error ? error.message : String(error);
            const subtaskElapsedMs = Number((performance.now() - subtaskStartedAt).toFixed(2));

            subtaskManager.fail(subtask.id, errorText);
            await subtaskManager.save();

            await hookManager.emit('subtask_failed', 'subtask failed', {
              taskId: task.id,
              subtaskId: subtask.id,
              title: subtask.title,
              error: errorText,
              elapsedMs: subtaskElapsedMs,
            });

            return {
              title: subtask.title,
              output: `错误：${errorText}`,
              status: 'failed',
            };
          }
        })
      );

      const finalAnswer =
        subtasks.length > 1
          ? mergeSubtaskResults(subtaskResults)
          : subtaskResults[0]?.output || 'none';

      console.log('[Final Answer]');
      console.log(finalAnswer);
      console.log('');

      if (finalAnswer) {
        const workflowElapsedMs = Number((performance.now() - currentWorkflowStartedAt).toFixed(2));

        taskManager.completeTask(task.id, finalAnswer);
        await taskManager.save();

        await hookManager.emit('task_completed', 'task completed', {
          taskId: task.id,
          title: task.title,
          status: 'done',
          elapsedMs: workflowElapsedMs,
        });

        await hookManager.emit('workflow_completed', 'workflow completed', {
          taskId: task.id,
          input: currentWorkflowInput,
          elapsedMs: workflowElapsedMs,
          outputLength: finalAnswer.length,
        });

        contextManager.recordAssistant(finalAnswer);
        await contextManager.save();
      }

      await hookManager.emit('assistant_output', 'assistant finished', {
        outputLength: finalAnswer.length,
      });
    }
  } catch (error) {
    const errorText = error instanceof Error ? error.message : String(error);
    const workflowElapsedMs = currentWorkflowStartedAt > 0
      ? Number((performance.now() - currentWorkflowStartedAt).toFixed(2))
      : 0;

    const activeTask = taskManager.getActiveTask();
    if (activeTask) {
      taskManager.failTask(activeTask.id, errorText);
      await taskManager.save();

      await hookManager.emit('task_failed', 'task failed', {
        taskId: activeTask.id,
        title: activeTask.title,
        error: errorText,
        elapsedMs: workflowElapsedMs,
      });
    }

    if (currentWorkflowStartedAt > 0) {
      await hookManager.emit('workflow_failed', 'workflow failed', {
        taskId: currentWorkflowTaskId || null,
        input: currentWorkflowInput,
        elapsedMs: workflowElapsedMs,
        error: errorText,
      });
    }

    await hookManager.emit('error', 'runtime failed', {
      error: errorText,
    });

    throw error;
  } finally {
    rl.close();
  }

  console.log('已退出。');
}

const __isMain = typeof require !== 'undefined' && require.main === module;
if (__isMain) {
main().catch((error) => {
  console.error('启动失败：', error);
  process.exit(1);
});
}