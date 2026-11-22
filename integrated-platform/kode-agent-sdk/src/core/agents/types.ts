export type WorkerRole =
  | 'planner'
  | 'repo_analyzer'
  | 'file_reader'
  | 'executor'
  | 'general'
  | 'synthesizer';

export type SharedPrompts = {
  contextPrompt: string;
  memoryPrompt: string;
  auditPrompt: string;
  permissionPrompt: string;
  skillsPrompt: string;
};

export type WorkerRunResult = {
  role: WorkerRole;
  output: string;
};

export type OrchestrationResult = {
  plannerOutput: string;
  workerResults: WorkerRunResult[];
  finalAnswer: string;
};