export type TaskStatus =
  | 'pending'
  | 'running'
  | 'blocked'
  | 'done'
  | 'failed'
  | 'canceled';

export type TaskPriority = 'low' | 'normal' | 'high' | 'critical';

export type TaskItem = {
  id: string;
  title: string;
  description: string;
  sourceInput: string;
  status: TaskStatus;
  priority: TaskPriority;
  createdAt: string;
  updatedAt: string;
  startedAt?: string;
  finishedAt?: string;
  result?: string;
  error?: string;
  attempts: number;
  tags: string[];
  parentId?: string;
};

export type TaskManagerOptions = {
  logFilePath?: string;
  maxItems?: number;
};