import type {
  PermissionCategory,
  PermissionDecision,
  PermissionManagerOptions,
  PermissionReview,
} from './types';

function nowIso(): string {
  return new Date().toISOString();
}

function normalize(text: string): string {
  return text.toLowerCase().replace(/\s+/g, ' ').trim();
}

function includesAny(text: string, keywords: string[]): boolean {
  const q = normalize(text);
  return keywords.some((kw) => q.includes(normalize(kw)));
}

export class PermissionManager {
  private readonly maxRecords: number;
  private readonly reviews: PermissionReview[] = [];

  constructor(options: PermissionManagerOptions = {}) {
    this.maxRecords = options.maxRecords ?? 20;
  }

  decide(toolName: string): PermissionReview {
    const category = this.classifyTool(toolName);
    const decision = this.defaultDecision(category);
    const reason = this.reasonFor(category);

    return {
      toolName,
      category,
      decision,
      reason,
      ts: nowIso(),
    };
  }

  record(review: PermissionReview): void {
    this.reviews.push(review);

    if (this.reviews.length > this.maxRecords) {
      this.reviews.splice(0, this.reviews.length - this.maxRecords);
    }
  }

  getRecentReviews(): PermissionReview[] {
    return [...this.reviews];
  }

  buildPermissionsPrompt(): string {
    const policyLines = [
      '## Permissions Policy',
      '- read_only: 自动允许',
      '- write: 需要确认',
      '- execute: 需要确认',
      '- network: 需要确认',
      '- destructive: 默认拒绝',
      '- unknown: 默认确认',
      '',
      'Recent Decisions:',
    ];

    if (this.reviews.length === 0) {
      policyLines.push('- none');
      return policyLines.join('\n');
    }

    for (const review of this.reviews.slice(-10)) {
      policyLines.push(
        `- [${review.decision}] ${review.toolName} (${review.category}) | ${review.reason}`
      );
    }

    return policyLines.join('\n');
  }

  private classifyTool(toolName: string): PermissionCategory {
    const name = normalize(toolName);

    const destructiveKeywords = [
      'delete',
      'remove',
      'unlink',
      'rm',
      'destroy',
      'drop',
      'format',
      'wipe',
      'purge',
    ];

    const writeKeywords = [
      'write',
      'edit',
      'append',
      'replace',
      'create',
      'mkdir',
      'touch',
      'copy',
      'move',
      'rename',
      'save',
    ];

    const executeKeywords = [
      'bash',
      'shell',
      'exec',
      'command',
      'run',
      'terminal',
      'sudo',
      'powershell',
    ];

    const networkKeywords = [
      'http',
      'fetch',
      'curl',
      'wget',
      'request',
      'download',
      'upload',
      'network',
      'api',
    ];

    const readKeywords = [
      'read',
      'list',
      'glob',
      'find',
      'cat',
      'view',
      'show',
      'inspect',
      'search',
      'scan',
      'stat',
      'pwd',
      'ls',
    ];

    if (includesAny(name, destructiveKeywords)) return 'destructive';
    if (includesAny(name, readKeywords)) return 'read_only';
    if (includesAny(name, writeKeywords)) return 'write';
    if (includesAny(name, executeKeywords)) return 'execute';
    if (includesAny(name, networkKeywords)) return 'network';

    return 'unknown';
  }

  private defaultDecision(category: PermissionCategory): PermissionDecision {
    switch (category) {
      case 'read_only':
        return 'allow';
      case 'destructive':
        return 'deny';
      case 'write':
      case 'execute':
      case 'network':
      case 'unknown':
      default:
        return 'ask';
    }
  }

  private reasonFor(category: PermissionCategory): string {
    switch (category) {
      case 'read_only':
        return '只读工具，自动允许';
      case 'write':
        return '涉及写入/修改，需确认';
      case 'execute':
        return '涉及执行命令，需确认';
      case 'network':
        return '涉及网络访问，需确认';
      case 'destructive':
        return '高风险破坏性操作，默认拒绝';
      case 'unknown':
      default:
        return '无法准确分类，默认确认';
    }
  }
}