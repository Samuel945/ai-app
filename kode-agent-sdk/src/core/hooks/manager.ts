import { mkdir, readFile, writeFile } from 'fs/promises';
import { dirname } from 'path';
import type { HookEvent, HookManagerOptions, HookEventType } from './types';

type AnyHookEventType = HookEventType | (string & {});

type StoredHookEvent = Omit<HookEvent, 'type'> & {
  type: AnyHookEventType;
};

type HookRecordFile = {
  events: StoredHookEvent[];
  updatedAt: string;
};

function nowIso(): string {
  return new Date().toISOString();
}

function safeMessage(message: string): string {
  return message.replace(/\s+/g, ' ').trim();
}

export class HookManager {
  private readonly logFilePath: string;
  private readonly maxEntries: number;
  private events: StoredHookEvent[] = [];

  constructor(options: HookManagerOptions = {}) {
    this.logFilePath = options.logFilePath ?? './.kode/hooks-audit.json';
    this.maxEntries = options.maxEntries ?? 300;
  }

  async load(): Promise<void> {
    try {
      const raw = await readFile(this.logFilePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<HookRecordFile>;

      this.events = Array.isArray(parsed.events)
        ? parsed.events.filter((x): x is StoredHookEvent => this.isHookEvent(x))
        : [];
    } catch {
      this.events = [];
    }
  }

  async save(): Promise<void> {
    const dir = dirname(this.logFilePath);
    await mkdir(dir, { recursive: true });

    const payload: HookRecordFile = {
      events: this.events.slice(-this.maxEntries),
      updatedAt: nowIso(),
    };

    await writeFile(this.logFilePath, JSON.stringify(payload, null, 2), 'utf-8');
  }

  async emit(
    type: AnyHookEventType,
    message: string,
    data: Record<string, unknown> = {}
  ): Promise<void> {
    const event: StoredHookEvent = {
      type,
      ts: nowIso(),
      message: safeMessage(message),
      data,
    };

    this.events.push(event);

    if (this.events.length > this.maxEntries) {
      this.events = this.events.slice(-this.maxEntries);
    }

    await this.save();
  }

  getEvents(): HookEvent[] {
    return [...this.events] as HookEvent[];
  }

  buildAuditPrompt(): string {
    if (!this.events.length) {
      return ['## Hooks Audit', '- none'].join('\n');
    }

    const lines = this.events.slice(-20).map((event) => {
      const dataText =
        event.data && Object.keys(event.data).length > 0
          ? ` | data=${JSON.stringify(event.data)}`
          : '';
      return `- [${event.type}] ${event.message}${dataText}`;
    });

    return ['## Hooks Audit', ...lines].join('\n');
  }

  private isHookEvent(value: unknown): value is StoredHookEvent {
    if (!value || typeof value !== 'object') return false;

    const v = value as Partial<StoredHookEvent>;
    return (
      typeof v.type === 'string' &&
      typeof v.ts === 'string' &&
      typeof v.message === 'string'
    );
  }
}