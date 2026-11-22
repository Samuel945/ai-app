export type HookEventType =
  | 'session_start'
  | 'session_end'
  | 'user_input'
  | 'context_updated'
  | 'skill_selected'
  | 'permission_required'
  | 'memory_updated'
  | 'task_created'
  | 'task_started'
  | 'task_updated'
  | 'task_completed'
  | 'task_failed'
  | 'subtask_created'
  | 'subtask_started'
  | 'subtask_completed'
  | 'subtask_failed'
  | 'assistant_output'
  | 'error';

export type HookEvent = {
  type: HookEventType;
  ts: string;
  message: string;
  data?: Record<string, unknown>;
};

export type HookManagerOptions = {
  logFilePath?: string;
  maxEntries?: number;
};