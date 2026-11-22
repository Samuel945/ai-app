import { mkdir, readFile, writeFile } from 'fs/promises';
import { dirname } from 'path';
import type { SubtaskItem, SubtaskManagerOptions } from './types';

type SubtaskStoreFile = {
  subtasks: SubtaskItem[];
  updatedAt: string;
};

function nowIso(): string {
  return new Date().toISOString();
}

function createId(): string {
  return `sub_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function cleanText(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

function splitClauses(input: string): string[] {
  const raw = cleanText(input);
  if (!raw) return [];

  // 先按强分隔符拆
  const byStrong = raw
    .split(/[。！？!?；;\n]/g)
    .map((x) => cleanText(x))
    .filter(Boolean);

  // 如果只有一段，再尝试按并列连接词拆
  if (byStrong.length <= 1) {
    const bySoft = raw
      .split(/(?:以及|并且|同时|然后|再|和|与|及)/g)
      .map((x) => cleanText(x))
      .filter((x) => x.length >= 4);

    if (bySoft.length > 1) return bySoft;
  }

  return byStrong.length ? byStrong : [raw];
}

function buildTitle(text: string): string {
  const t = cleanText(text);
  if (!t) return '未命名子任务';
  if (t.length <= 24) return t;
  return `${t.slice(0, 24)}...`;
}

export class SubtaskManager {
  private readonly logFilePath: string;
  private readonly maxItems: number;
  private subtasks: SubtaskItem[] = [];

  constructor(options: SubtaskManagerOptions = {}) {
    this.logFilePath = options.logFilePath ?? './.kode/subtasks.json';
    this.maxItems = options.maxItems ?? 300;
  }

  async load(): Promise<void> {
    try {
      const raw = await readFile(this.logFilePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<SubtaskStoreFile>;
      this.subtasks = Array.isArray(parsed.subtasks)
        ? parsed.subtasks.filter((x): x is SubtaskItem => this.isSubtaskItem(x))
        : [];
    } catch {
      this.subtasks = [];
    }
  }

  async save(): Promise<void> {
    const dir = dirname(this.logFilePath);
    await mkdir(dir, { recursive: true });

    const payload: SubtaskStoreFile = {
      subtasks: this.subtasks.slice(-this.maxItems),
      updatedAt: nowIso(),
    };

    await writeFile(this.logFilePath, JSON.stringify(payload, null, 2), 'utf-8');
  }

  getSubtasks(): SubtaskItem[] {
    return [...this.subtasks];
  }

  getByTaskId(taskId: string): SubtaskItem[] {
    return this.subtasks.filter((x) => x.taskId === taskId);
  }

  createFromTask(taskId: string, sourceInput: string): SubtaskItem[] {
    const parts = splitClauses(sourceInput);

    const result = parts.map((part, index) => {
      const title = buildTitle(part);
      const now = nowIso();

      const item: SubtaskItem = {
        id: createId(),
        taskId,
        title: `${index + 1}. ${title}`,
        description: part,
        status: 'pending',
        createdAt: now,
        updatedAt: now,
      };

      this.subtasks.push(item);
      return item;
    });

    this.trim();
    return result;
  }

  start(subtaskId: string): SubtaskItem | undefined {
    const item = this.find(subtaskId);
    if (!item) return undefined;

    item.status = 'running';
    item.startedAt = item.startedAt ?? nowIso();
    item.updatedAt = nowIso();
    return item;
  }

  complete(subtaskId: string, result: string): SubtaskItem | undefined {
    const item = this.find(subtaskId);
    if (!item) return undefined;

    item.status = 'done';
    item.result = result;
    item.finishedAt = nowIso();
    item.updatedAt = nowIso();
    return item;
  }

  fail(subtaskId: string, error: string): SubtaskItem | undefined {
    const item = this.find(subtaskId);
    if (!item) return undefined;

    item.status = 'failed';
    item.error = error;
    item.finishedAt = nowIso();
    item.updatedAt = nowIso();
    return item;
  }

  buildSubtaskPrompt(taskId: string): string {
    const items = this.getByTaskId(taskId);

    const lines: string[] = ['## Subtasks'];

    if (!items.length) {
      lines.push('- none');
      return lines.join('\n');
    }

    for (const item of items) {
      lines.push(`- [${item.status}] ${item.title}`);
      lines.push(`  - id: ${item.id}`);
      lines.push(`  - description: ${item.description}`);
      if (item.result) lines.push(`  - result: ${item.result}`);
      if (item.error) lines.push(`  - error: ${item.error}`);
    }

    return lines.join('\n');
  }

  private find(id: string): SubtaskItem | undefined {
    return this.subtasks.find((x) => x.id === id);
  }

  private trim(): void {
    if (this.subtasks.length > this.maxItems) {
      this.subtasks = this.subtasks.slice(-this.maxItems);
    }
  }

  private isSubtaskItem(value: unknown): value is SubtaskItem {
    if (!value || typeof value !== 'object') return false;
    const v = value as Partial<SubtaskItem>;

    return (
      typeof v.id === 'string' &&
      typeof v.taskId === 'string' &&
      typeof v.title === 'string' &&
      typeof v.description === 'string' &&
      typeof v.status === 'string' &&
      typeof v.createdAt === 'string' &&
      typeof v.updatedAt === 'string'
    );
  }
}