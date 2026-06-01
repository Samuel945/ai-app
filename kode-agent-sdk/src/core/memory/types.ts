export type MemoryKind =
  | 'preference'
  | 'fact'
  | 'task'
  | 'decision';

export type MemorySource = 'user' | 'assistant' | 'system';

export type MemoryItem = {
  id: string;
  kind: MemoryKind;
  content: string;
  source: MemorySource;
  confidence: number;
  ts: string;
};

export type MemoryManagerOptions = {
  logFilePath?: string;
  maxItems?: number;
};