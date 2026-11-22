export type ContextRole = 'user' | 'assistant' | 'system';

export type ContextTurn = {
  role: ContextRole;
  content: string;
  ts: string;
};

export type ContextState = {
  summary: string;
  recentTurns: ContextTurn[];
  activeGoal: string;
  facts: string[];
  updatedAt: string;
};

export type ContextManagerOptions = {
  maxTurns?: number;
  maxSummaryChars?: number;
  maxFacts?: number;
};