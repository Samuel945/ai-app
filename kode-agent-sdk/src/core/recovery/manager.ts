import type {
  RecoveryDecision,
  RecoveryKind,
  RecoveryManagerOptions,
} from './types';

const DEFAULT_OPTIONS = {
  maxContinuationAttempts: 2,
  maxCompactAttempts: 2,
  maxTransportAttempts: 3,
  backoffBaseMs: 300,
  backoffMaxMs: 5000,
};

function normalizeText(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function includesAny(text: string, keywords: string[]): string | undefined {
  const q = normalizeText(text);
  return keywords.find((kw) => q.includes(normalizeText(kw)));
}

function extractErrorText(error: unknown): string {
  if (error instanceof Error) return error.message || error.name || 'unknown error';
  return String(error ?? 'unknown error');
}

export class RecoveryManager {
  private readonly maxContinuationAttempts: number;
  private readonly maxCompactAttempts: number;
  private readonly maxTransportAttempts: number;
  private readonly backoffBaseMs: number;
  private readonly backoffMaxMs: number;

  constructor(options: RecoveryManagerOptions = {}) {
    this.maxContinuationAttempts =
      options.maxContinuationAttempts ?? DEFAULT_OPTIONS.maxContinuationAttempts;
    this.maxCompactAttempts = options.maxCompactAttempts ?? DEFAULT_OPTIONS.maxCompactAttempts;
    this.maxTransportAttempts =
      options.maxTransportAttempts ?? DEFAULT_OPTIONS.maxTransportAttempts;
    this.backoffBaseMs = options.backoffBaseMs ?? DEFAULT_OPTIONS.backoffBaseMs;
    this.backoffMaxMs = options.backoffMaxMs ?? DEFAULT_OPTIONS.backoffMaxMs;
  }

  decide(error: unknown): RecoveryDecision {
    const text = normalizeText(extractErrorText(error));

    const compactMatch = includesAny(text, [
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

    const backoffMatch = includesAny(text, [
      'timeout',
      'timed out',
      'etimedout',
      'ecconnreset',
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

    const continueMatch = includesAny(text, [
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