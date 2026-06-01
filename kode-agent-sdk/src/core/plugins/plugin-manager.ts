import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import * as path from 'node:path';

import type { PluginManifest, SelectedPlugin } from './types';

type PluginManagerOptions = {
  manifestPath?: string;
  maxTopK?: number;
};

const DEFAULT_PLUGINS: PluginManifest[] = [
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
    prompt:
      '当用户涉及文件读取、目录浏览、项目结构分析、源码定位时优先考虑该插件。',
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
    prompt:
      '当用户需要运行命令、执行脚本、检查环境、构建或调试时优先考虑该插件。',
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
    prompt:
      '当用户要求分解任务、追踪进度、汇总结果时优先考虑该插件。',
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
    prompt:
      '当用户要求保存偏好、记住事实、回忆上下文时优先考虑该插件。',
  },
];

function normalizeText(text: string): string {
  return String(text ?? '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

function countHits(text: string, keywords: string[] = []): number {
  const q = normalizeText(text);
  let hits = 0;

  for (const kw of keywords) {
    const n = normalizeText(kw);
    if (!n) continue;
    if (q.includes(n)) hits += 1;
  }

  return hits;
}

function safeJsonParse<T>(raw: string, fallback: T): T {
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export class PluginManager {
  private readonly manifestPath: string;
  private readonly maxTopK: number;
  private plugins: PluginManifest[] = [];

  constructor(options: PluginManagerOptions = {}) {
    this.manifestPath = options.manifestPath ?? path.resolve('.kode/plugins.json');
    this.maxTopK = options.maxTopK ?? 3;
  }

  async load(): Promise<void> {
    const external = await this.loadExternalManifests();
    const merged = [...DEFAULT_PLUGINS, ...external];

    // 去重：后加载的 external 同 id 覆盖默认项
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
    const q = normalizeText(userInput);
    const name = normalizeText(plugin.name);
    const desc = normalizeText(plugin.description || '');

    let score = 0;

    if (name && q.includes(name)) score += 20;
    if (desc && q.includes(desc)) score += 8;

    score += countHits(q, plugin.keywords) * 6;
    score += countHits(q, plugin.commands) * 3;

    for (const cap of plugin.capabilities ?? []) {
      const token = normalizeText(cap);
      if (token && q.includes(token)) score += 5;
    }

    // 额外的意图词补强
    const intentMap: Record<string, string[]> = {
      fs: ['文件', '目录', '仓库', '结构', '读取', '分析代码', '源码', 'path', 'file', 'folder'],
      bash: ['命令', '终端', '运行', '执行', 'shell', 'bash', 'script'],
      http: ['网络', '网页', '接口', '请求', 'http', 'api', 'fetch'],
      memory: ['记住', '偏好', '记忆', '保存', '回忆', 'memory'],
      task: ['任务', '拆分', '计划', '子任务', '跟踪', 'todo'],
      custom: [],
    };

    for (const cap of plugin.capabilities ?? []) {
      score += countHits(q, intentMap[cap] ?? []) * 2;
    }

    return score;
  }

  private buildReason(userInput: string, plugin: PluginManifest, score: number): string {
    const hits: string[] = [];

    if (countHits(userInput, [plugin.name]) > 0) hits.push('命中名称');
    if (countHits(userInput, plugin.keywords) > 0) hits.push('命中关键词');
    if (countHits(userInput, plugin.commands) > 0) hits.push('命中命令');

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
      const parsed = safeJsonParse<unknown>(raw, []);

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
}