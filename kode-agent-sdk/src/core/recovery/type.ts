export type RecoveryKind = 'continue' | 'compact' | 'backoff' | 'fail';

export type RecoveryDecision = {
  kind: RecoveryKind;
  reason: string;
  match?: string;
};

export type RecoveryManagerOptions = {
  maxContinuationAttempts?: number;
  maxCompactAttempts?: number;
  maxTransportAttempts?: number;
  backoffBaseMs?: number;
  backoffMaxMs?: number;
};