import { mkdir, readFile, writeFile } from 'fs/promises';
import { dirname } from 'path';
import type { TaskItem, TaskManagerOptions, TaskPriority, TaskStatus } from './types';

type TaskStoreFile = {
  tasks: TaskItem[];
  updatedAt: string;
};

function nowIso(): string {
  return new Date().toISOString();
}

function createId(): string {
  return `task_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function normalize(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function cleanText(raw: string): string {
  return raw.replace(/\s+/g, ' ').trim();
}

function summarizeTitle(input: string): string {
  const text = cleanText(input);
  if (!text) return '未命名任务';
  if (text.length <= 28) return text;
  return `${text.slice(0, 28)}...`;
}

function inferTags(input: string): string[] {
  const q = normalize(input);
  const tags: string[] = [];

  const rules: Array<{ tag: string; keywords: string[] }> = [
    {
      tag: 'repo',
      keywords: ['仓库', '项目结构', '目录', '入口文件', '分析仓库', 'repo', 'project', 'structure'],
    },
    {
      tag: 'file',
      keywords: ['读取文件', '查看文件', '总结文件', '分析文件', 'file', 'read', 'summary'],
    },
    {
      tag: 'exec',
      keywords: ['运行', '执行', 'bash', 'shell', '命令', 'npm', 'pnpm', 'node', 'build', 'test'],
    },
    {
      tag: 'memory',
      keywords: ['memory', '记住', '偏好', '保存到 memory'],
    },
    {
      tag: 'plan',
      keywords: ['计划', '拆分', '规划', '步骤'],
    },
  ];

  for (const rule of rules) {
    if (rule.keywords.some((kw) => q.includes(normalize(kw)))) {
      tags.push(rule.tag);
    }
  }

  return tags;
}

export class TaskManager {
  private readonly logFilePath: string;
  private readonly maxItems: number;
  private tasks: TaskItem[] = [];

  constructor(options: TaskManagerOptions = {}) {
    this.logFilePath = options.logFilePath ?? './.kode/tasks.json';
    this.maxItems = options.maxItems ?? 200;
  }

  async load(): Promise<void> {
    try {
      const raw = await readFile(this.logFilePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<TaskStoreFile>;
      this.tasks = Array.isArray(parsed.tasks)
        ? parsed.tasks.filter((x): x is TaskItem => this.isTaskItem(x))
        : [];
    } catch {
      this.tasks = [];
    }
  }

  async save(): Promise<void> {
    const dir = dirname(this.logFilePath);
    await mkdir(dir, { recursive: true });

    const payload: TaskStoreFile = {
      tasks: this.tasks.slice(-this.maxItems),
      updatedAt: nowIso(),
    };

    await writeFile(this.logFilePath, JSON.stringify(payload, null, 2), 'utf-8');
  }

  getTasks(): TaskItem[] {
    return [...this.tasks];
  }

  getRecentTasks(limit = 10): TaskItem[] {
    return this.tasks.slice(-limit);
  }

  getActiveTask(): TaskItem | undefined {
    return [...this.tasks].reverse().find((task) => task.status === 'running' || task.status === 'pending');
  }

  createTask(params: {
    sourceInput: string;
    title?: string;
    description?: string;
    priority?: TaskPriority;
    parentId?: string;
  }): TaskItem {
    const sourceInput = cleanText(params.sourceInput);
    const title = cleanText(params.title ?? summarizeTitle(sourceInput));
    const description = cleanText(params.description ?? sourceInput);
    const tags = inferTags(sourceInput);

    const task: TaskItem = {
      id: createId(),
      title,
      description,
      sourceInput,
      status: 'pending',
      priority: params.priority ?? 'normal',
      createdAt: nowIso(),
      updatedAt: nowIso(),
      attempts: 0,
      tags,
      parentId: params.parentId,
    };

    this.tasks.push(task);
    this.trim();
    return task;
  }

  startTask(taskId: string): TaskItem | undefined {
    const task = this.findTask(taskId);
    if (!task) return undefined;

    task.status = 'running';
    task.startedAt = task.startedAt ?? nowIso();
    task.updatedAt = nowIso();
    task.attempts += 1;

    return task;
  }

  updateTask(taskId: string, patch: Partial<Pick<TaskItem, 'title' | 'description' | 'status' | 'result' | 'error' | 'priority' | 'tags' | 'parentId'>>): TaskItem | undefined {
    const task = this.findTask(taskId);
    if (!task) return undefined;

    if (typeof patch.title === 'string') task.title = cleanText(patch.title);
    if (typeof patch.description === 'string') task.description = cleanText(patch.description);
    if (patch.status) task.status = patch.status;
    if (typeof patch.result === 'string') task.result = patch.result;
    if (typeof patch.error === 'string') task.error = patch.error;
    if (patch.priority) task.priority = patch.priority;
    if (Array.isArray(patch.tags)) task.tags = [...patch.tags];
    if (typeof patch.parentId === 'string') task.parentId = patch.parentId;

    task.updatedAt = nowIso();
    return task;
  }

  completeTask(taskId: string, result: string): TaskItem | undefined {
    const task = this.findTask(taskId);
    if (!task) return undefined;

    task.status = 'done';
    task.result = result;
    task.finishedAt = nowIso();
    task.updatedAt = nowIso();

    return task;
  }

  failTask(taskId: string, error: string): TaskItem | undefined {
    const task = this.findTask(taskId);
    if (!task) return undefined;

    task.status = 'failed';
    task.error = error;
    task.finishedAt = nowIso();
    task.updatedAt = nowIso();

    return task;
  }

  cancelTask(taskId: string): TaskItem | undefined {
    const task = this.findTask(taskId);
    if (!task) return undefined;

    task.status = 'canceled';
    task.finishedAt = nowIso();
    task.updatedAt = nowIso();

    return task;
  }

  buildTaskPrompt(): string {
    const active = this.getActiveTask();
    const recent = this.getRecentTasks(8);

    const lines: string[] = ['## Tasks'];

    lines.push('### Active Task');
    if (!active) {
      lines.push('- none');
    } else {
      lines.push(`- id: ${active.id}`);
      lines.push(`- title: ${active.title}`);
      lines.push(`- status: ${active.status}`);
      lines.push(`- priority: ${active.priority}`);
      lines.push(`- tags: ${active.tags.length ? active.tags.join(', ') : 'none'}`);
      lines.push(`- description: ${active.description}`);
    }

    lines.push('### Recent Tasks');
    if (!recent.length) {
      lines.push('- none');
    } else {
      for (const task of recent) {
        lines.push(
          `- [${task.status}] ${task.title} (${task.id})`
        );
      }
    }

    return lines.join('\n');
  }

  private findTask(taskId: string): TaskItem | undefined {
    return this.tasks.find((task) => task.id === taskId);
  }

  private trim(): void {
    if (this.tasks.length > this.maxItems) {
      this.tasks = this.tasks.slice(-this.maxItems);
    }
  }

  private isTaskItem(value: unknown): value is TaskItem {
    if (!value || typeof value !== 'object') return false;
    const v = value as Partial<TaskItem>;

    return (
      typeof v.id === 'string' &&
      typeof v.title === 'string' &&
      typeof v.description === 'string' &&
      typeof v.sourceInput === 'string' &&
      typeof v.status === 'string' &&
      typeof v.priority === 'string' &&
      typeof v.createdAt === 'string' &&
      typeof v.updatedAt === 'string' &&
      typeof v.attempts === 'number' &&
      Array.isArray(v.tags)
    );
  }
}