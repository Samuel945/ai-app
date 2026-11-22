export type PermissionDecision = 'allow' | 'ask' | 'deny';

export type PermissionCategory =
  | 'read_only'
  | 'write'
  | 'execute'
  | 'network'
  | 'destructive'
  | 'unknown';

export type PermissionReview = {
  toolName: string;
  category: PermissionCategory;
  decision: PermissionDecision;
  reason: string;
  ts: string;
};

export type PermissionManagerOptions = {
  maxRecords?: number;
};