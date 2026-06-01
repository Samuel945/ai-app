import { Hooks } from './hooks';

export type PermissionDecisionMode = 'auto' | 'approval' | 'readonly' | (string & {});

export interface PermissionConfig {
  mode: PermissionDecisionMode;
  requireApprovalTools?: string[];
  allowTools?: string[];
  denyTools?: string[];
  metadata?: Record<string, any>;
}

export interface SubAgentConfig {
  templates?: string[];
  depth: number;
  inheritConfig?: boolean;
  overrides?: {
    permission?: PermissionConfig;
    todo?: TodoConfig;
  };
}

export interface TodoConfig {
  enabled: boolean;
  remindIntervalSteps?: number;
  storagePath?: string;
  reminderOnStart?: boolean;
}

export interface AgentTemplateDefinition {
  id: string;
  name?: string;
  desc?: string;
  version?: string;
  systemPrompt: string;
  model?: string;
  sandbox?: Record<string, any>;
  tools?: '*' | string[];
  permission?: PermissionConfig;
  runtime?: TemplateRuntimeConfig;
  hooks?: Hooks;
  metadata?: Record<string, any>;
}

export interface TemplateRuntimeConfig {
  exposeThinking?: boolean;
  retainThinking?: boolean;
  multimodalContinuation?: 'history';
  multimodalRetention?: { keepRecent?: number };
  todo?: TodoConfig;
  subagents?: SubAgentConfig;
  metadata?: Record<string, any>;
}

type TemplateOverride = Partial<
  Pick<
    AgentTemplateDefinition,
    'name' | 'desc' | 'version' | 'systemPrompt' | 'model' | 'sandbox' | 'tools' | 'permission' | 'runtime' | 'hooks' | 'metadata'
  >
>;

function mergeRecord<T extends Record<string, any> | undefined>(base: T, override: T): T {
  if (!base && !override) return undefined as T;
  return {
    ...(base ?? {}),
    ...(override ?? {}),
  } as T;
}

function mergePermission(base?: PermissionConfig, override?: PermissionConfig): PermissionConfig | undefined {
  if (!base && !override) return undefined;
  if (!base) return override;
  if (!override) return base;

  return {
    ...base,
    ...override,
    requireApprovalTools: override.requireApprovalTools ?? base.requireApprovalTools,
    allowTools: override.allowTools ?? base.allowTools,
    denyTools: override.denyTools ?? base.denyTools,
    metadata: mergeRecord(base.metadata, override.metadata),
  };
}

function mergeTodo(base?: TodoConfig, override?: TodoConfig): TodoConfig | undefined {
  if (!base && !override) return undefined;
  if (!base) return override;
  if (!override) return base;

  return {
    ...base,
    ...override,
  };
}

function mergeSubAgentConfig(base?: SubAgentConfig, override?: SubAgentConfig): SubAgentConfig | undefined {
  if (!base && !override) return undefined;
  if (!base) return override;
  if (!override) return base;

  return {
    ...base,
    ...override,
    templates: override.templates ?? base.templates,
    inheritConfig: override.inheritConfig ?? base.inheritConfig,
    overrides: {
      permission: mergePermission(base.overrides?.permission, override.overrides?.permission),
      todo: mergeTodo(base.overrides?.todo, override.overrides?.todo),
    },
  };
}

function mergeRuntime(base?: TemplateRuntimeConfig, override?: TemplateRuntimeConfig): TemplateRuntimeConfig | undefined {
  if (!base && !override) return undefined;
  if (!base) return override;
  if (!override) return base;

  return {
    ...base,
    ...override,
    multimodalRetention: override.multimodalRetention ?? base.multimodalRetention,
    todo: mergeTodo(base.todo, override.todo),
    subagents: mergeSubAgentConfig(base.subagents, override.subagents),
    metadata: mergeRecord(base.metadata, override.metadata),
  };
}

export class AgentTemplateRegistry {
  private templates = new Map<string, AgentTemplateDefinition>();

  register(template: AgentTemplateDefinition): void {
    if (!template.id || !template.id.trim()) {
      throw new Error('Template id is required');
    }
    if (!template.systemPrompt || !template.systemPrompt.trim()) {
      throw new Error(`Template ${template.id} must provide a non-empty systemPrompt`);
    }

    const normalized: AgentTemplateDefinition = {
      ...template,
      id: template.id.trim(),
      name: template.name?.trim(),
      desc: template.desc?.trim(),
      version: template.version?.trim(),
      systemPrompt: template.systemPrompt.trim(),
    };

    this.templates.set(normalized.id, normalized);
  }

  bulkRegister(templates: AgentTemplateDefinition[]): void {
    for (const tpl of templates) {
      this.register(tpl);
    }
  }

  has(id: string): boolean {
    return this.templates.has(id);
  }

  get(id: string): AgentTemplateDefinition {
    const tpl = this.templates.get(id);
    if (!tpl) {
      throw new Error(`Template not found: ${id}`);
    }
    return tpl;
  }

  list(): AgentTemplateDefinition[] {
    return Array.from(this.templates.values());
  }

  /**
   * 解析模板并允许覆盖部分配置。
   * 这一步是为了后续支持：
   * - skill 组合
   * - 子 agent 继承
   * - 不同任务动态切换 prompt / tools / permission
   */
  resolve(id: string, overrides?: TemplateOverride): AgentTemplateDefinition {
    const base = this.get(id);

    return {
      ...base,
      ...overrides,
      systemPrompt: (overrides?.systemPrompt ?? base.systemPrompt).trim(),
      name: overrides?.name ?? base.name,
      desc: overrides?.desc ?? base.desc,
      version: overrides?.version ?? base.version,
      model: overrides?.model ?? base.model,
      sandbox: mergeRecord(base.sandbox, overrides?.sandbox),
      tools: overrides?.tools ?? base.tools,
      permission: mergePermission(base.permission, overrides?.permission),
      runtime: mergeRuntime(base.runtime, overrides?.runtime),
      hooks: overrides?.hooks ?? base.hooks,
      metadata: mergeRecord(base.metadata, overrides?.metadata),
    };
  }
}