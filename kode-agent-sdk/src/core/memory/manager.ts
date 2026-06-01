import { mkdir, readFile, writeFile } from 'fs/promises';
import { dirname } from 'path';
import type {
  MemoryItem,
  MemoryKind,
  MemoryManagerOptions,
  MemorySource,
} from './types';

type MemoryStoreFile = {
  memories: MemoryItem[];
  updatedAt: string;
};

function nowIso(): string {
  return new Date().toISOString();
}

function createId(): string {
  return `mem_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

function normalize(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function cleanMemoryContent(raw: string): string {
  return raw
    .replace(/保存到\s*memory/gi, '')
    .replace(/存入\s*memory/gi, '')
    .replace(/写入\s*memory/gi, '')
    .replace(/加入\s*memory/gi, '')
    .replace(/加入记忆/gi, '')
    .replace(/[“”"'`]/g, '')
    .replace(/\s+/g, ' ')
    .replace(/[。.;；,，]+$/g, '')
    .trim();
}

function splitList(text: string): string[] {
  return text
    .split(/[、,，;；\n]/g)
    .map((x) => cleanMemoryContent(x))
    .filter(Boolean);
}

export class MemoryManager {
  private readonly logFilePath: string;
  private readonly maxItems: number;
  private memories: MemoryItem[] = [];

  constructor(options: MemoryManagerOptions = {}) {
    this.logFilePath = options.logFilePath ?? './.kode/memory.json';
    this.maxItems = options.maxItems ?? 200;
  }

  async load(): Promise<void> {
    try {
      const raw = await readFile(this.logFilePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<MemoryStoreFile>;
      this.memories = Array.isArray(parsed.memories)
        ? parsed.memories.filter((x): x is MemoryItem => this.isMemoryItem(x))
        : [];
    } catch {
      this.memories = [];
    }
  }

  async save(): Promise<void> {
    const dir = dirname(this.logFilePath);
    await mkdir(dir, { recursive: true });

    const payload: MemoryStoreFile = {
      memories: this.memories.slice(-this.maxItems),
      updatedAt: nowIso(),
    };

    await writeFile(this.logFilePath, JSON.stringify(payload, null, 2), 'utf-8');
  }

  getMemories(): MemoryItem[] {
    return [...this.memories];
  }

  getRecentMemories(limit = 20): MemoryItem[] {
    return this.memories.slice(-limit);
  }

  remember(
    kind: MemoryKind,
    content: string,
    source: MemorySource = 'user',
    confidence = 0.85
  ): boolean {
    const cleaned = cleanMemoryContent(content);
    if (!cleaned) return false;

    const key = this.memoryKey(kind, cleaned);
    const exists = this.memories.some((m) => this.memoryKey(m.kind, m.content) === key);
    if (exists) return false;

    this.memories.push({
      id: createId(),
      kind,
      content: cleaned,
      source,
      confidence,
      ts: nowIso(),
    });

    if (this.memories.length > this.maxItems) {
      this.memories = this.memories.slice(-this.maxItems);
    }

    return true;
  }

  recordFromUserInput(text: string): boolean {
    let changed = false;

    const rules: Array<{ kind: MemoryKind; regex: RegExp }> = [
      // 用户偏好：中文回答、先结论后步骤
      { kind: 'preference', regex: /用户偏好[:：]\s*([^\n]+)/i },

      // 我喜欢/我偏好/以后请/下次请/请始终...
      { kind: 'preference', regex: /(我喜欢|我偏好|以后请|下次请|请始终|请一直|请优先)\s*([^\n]+)/i },

      // 当前范围/关注/目标
      { kind: 'fact', regex: /当前(?:范围|关注|目标)[:：]\s*([^\n]+)/i },

      // 记住：xxx
      { kind: 'fact', regex: /记住[:：]?\s*([^\n]+)/i },

      // 保存到 memory: xxx
      { kind: 'fact', regex: /(?:保存|存入|加入)\s*到\s*memory[:：]?\s*([^\n]+)/i },
    ];

    for (const rule of rules) {
      const match = text.match(rule.regex);
      if (!match) continue;

      // preference 规则里有可能是双捕获组
      const rawTail = match[2] ?? match[1] ?? '';
      const tail = cleanMemoryContent(rawTail);
      if (!tail) continue;

      const items =
        rule.kind === 'preference' ? splitList(tail) : [tail];

      for (const item of items) {
        changed = this.remember(rule.kind, item, 'user', 0.95) || changed;
      }
    }

    return changed;
  }

  buildMemoryPrompt(): string {
    const prefs = this.memories.filter((m) => m.kind === 'preference').slice(-10);
    const facts = this.memories.filter((m) => m.kind === 'fact').slice(-10);
    const tasks = this.memories.filter((m) => m.kind === 'task').slice(-10);
    const decisions = this.memories.filter((m) => m.kind === 'decision').slice(-10);

    const lines: string[] = ['## Memory'];

    const pushSection = (title: string, items: MemoryItem[]) => {
      lines.push(`### ${title}`);
      if (!items.length) {
        lines.push('- none');
        return;
      }
      for (const item of items) {
        lines.push(`- ${item.content}`);
      }
    };

    pushSection('Preferences', prefs);
    pushSection('Facts', facts);
    pushSection('Tasks', tasks);
    pushSection('Decisions', decisions);

    return lines.join('\n');
  }

  private memoryKey(kind: MemoryKind, content: string): string {
    return `${kind}:${normalize(content)}`;
  }

  private isMemoryItem(value: unknown): value is MemoryItem {
    if (!value || typeof value !== 'object') return false;
    const v = value as Partial<MemoryItem>;
    return (
      typeof v.id === 'string' &&
      typeof v.kind === 'string' &&
      typeof v.content === 'string' &&
      typeof v.source === 'string' &&
      typeof v.confidence === 'number' &&
      typeof v.ts === 'string'
    );
  }
}