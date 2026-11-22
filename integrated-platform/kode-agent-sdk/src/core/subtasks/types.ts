export type SubtaskStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'failed'
  | 'blocked'
  | 'canceled';

export type SubtaskItem = {
  id: string;
  taskId: string;
  title: string;
  description: string;
  status: SubtaskStatus;
  createdAt: string;
  updatedAt: string;
  startedAt?: string;
  finishedAt?: string;
  result?: string;
  error?: string;
};

export type SubtaskManagerOptions = {
  logFilePath?: string;
  maxItems?: number;
};