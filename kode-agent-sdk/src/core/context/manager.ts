import { mkdir, readFile, writeFile } from 'fs/promises';
import { dirname } from 'path';

import { extractActiveGoal, extractFacts } from './extractors';
import type {
  ContextManagerOptions,
  ContextRole,
  ContextState,
  ContextTurn,
} from './types';

const DEFAULT_STATE: ContextState = {
  summary: '',
  recentTurns: [],
  activeGoal: '',
  facts: [],
  updatedAt: new Date().toISOString(),
};

function nowIso(): string {
  return new Date().toISOString();
}

function collapseText(text: string, maxLen = 120): string {
  const compact = text.replace(/\s+/g, ' ').trim();
  if (compact.length <= maxLen) return compact;
  return `${compact.slice(0, maxLen)}...`;
}

function normalizeFact(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

export class ContextManager {
  private state: ContextState = { ...DEFAULT_STATE };
  private readonly filePath: string;
  private readonly maxTurns: number;
  private readonly maxSummaryChars: number;
  private readonly maxFacts: number;

  constructor(filePath = './.kode/context.json', options: ContextManagerOptions = {}) {
    this.filePath = filePath;
    this.maxTurns = options.maxTurns ?? 8;
    this.maxSummaryChars = options.maxSummaryChars ?? 3000;
    this.maxFacts = options.maxFacts ?? 12;
  }

  async load(): Promise<void> {
    try {
      const raw = await readFile(this.filePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<ContextState>;

      this.state = {
        summary: typeof parsed.summary === 'string' ? parsed.summary : '',
        recentTurns: Array.isArray(parsed.recentTurns) ? (parsed.recentTurns as ContextTurn[]) : [],
        activeGoal: typeof parsed.activeGoal === 'string' ? parsed.activeGoal : '',
        facts: Array.isArray(parsed.facts) ? parsed.facts.filter((x): x is string => typeof x === 'string') : [],
        updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : nowIso(),
      };
    } catch {
      this.state = { ...DEFAULT_STATE };
    }
  }

  async save(): Promise<void> {
    this.state.updatedAt = nowIso();

    const dir = dirname(this.filePath);
    await mkdir(dir, { recursive: true });
    await writeFile(this.filePath, JSON.stringify(this.state, null, 2), 'utf-8');
  }

  observeUserInput(userInput: string): void {
    const nextGoal = extractActiveGoal(userInput, this.state.activeGoal);
    if (nextGoal.trim()) {
      this.state.activeGoal = nextGoal.trim();
    }

    const extractedFacts = extractFacts(userInput);
    this.addFacts(extractedFacts);

    this.state.updatedAt = nowIso();
  }

  setActiveGoal(goal: string): void {
    this.state.activeGoal = goal.trim();
    this.state.updatedAt = nowIso();
  }

  addFacts(facts: string[]): void {
    const merged = [...this.state.facts];

    for (const fact of facts) {
      const normalized = normalizeFact(fact);
      if (!normalized) continue;

      const exists = merged.some((x) => normalizeFact(x) === normalized);
      if (!exists) {
        merged.push(normalized);
      }
    }

    this.state.facts = merged.slice(-this.maxFacts);
    this.state.updatedAt = nowIso();
  }

  recordUser(content: string): void {
    this.appendTurn('user', content);
  }

  recordAssistant(content: string): void {
    this.appendTurn('assistant', content);
  }

  getState(): ContextState {
    return {
      summary: this.state.summary,
      recentTurns: [...this.state.recentTurns],
      activeGoal: this.state.activeGoal,
      facts: [...this.state.facts],
      updatedAt: this.state.updatedAt,
    };
  }

  buildContextPrompt(): string {
    const activeGoalBlock = this.state.activeGoal.trim() ? this.state.activeGoal.trim() : 'none';

    const factsBlock = this.state.facts.length
      ? this.state.facts.map((fact) => `- ${fact}`).join('\n')
      : '- none';

    const summaryBlock = this.state.summary.trim()
      ? this.state.summary.trim()
      : '- none';

    const recentBlock = this.state.recentTurns.length
      ? this.state.recentTurns
          .map((turn) => `- [${turn.role}] ${collapseText(turn.content, 180)}`)
          .join('\n')
      : '- none';

    return [
      '## Context Manager',
      `Active Goal: ${activeGoalBlock}`,
      'Facts:',
      factsBlock,
      'Summary:',
      summaryBlock,
      'Recent Turns:',
      recentBlock,
      `UpdatedAt: ${this.state.updatedAt}`,
    ].join('\n');
  }

  private appendTurn(role: ContextRole, content: string): void {
    const turn: ContextTurn = {
      role,
      content: content.trim(),
      ts: nowIso(),
    };

    this.state.recentTurns.push(turn);

    while (this.state.recentTurns.length > this.maxTurns) {
      const removed = this.state.recentTurns.shift();
      if (removed) {
        this.state.summary = this.appendToSummary(
          this.state.summary,
          `[${removed.role}] ${collapseText(removed.content, 220)}`
        );
      }
    }

    this.state.updatedAt = nowIso();
  }

  private appendToSummary(summary: string, line: string): string {
    const next = summary.trim()
      ? `${summary.trim()}\n- ${line}`
      : `- ${line}`;

    if (next.length <= this.maxSummaryChars) {
      return next;
    }

    return next.slice(next.length - this.maxSummaryChars);
  }
}