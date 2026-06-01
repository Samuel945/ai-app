/**
 * 操作队列模块
 *
 * 设计原则 (UNIX哲学):
 * - 简洁: 只负责队列管理，单一职责
 * - 模块化: 独立的队列逻辑，易于测试和维护
 * - 隔离: 与技能管理逻辑分离，专注于并发控制
 */

import { logger } from '../../utils/logger';

export enum OperationType {
  CREATE = 'create',
  RENAME = 'rename',
  EDIT = 'edit',
  DELETE = 'delete',
  RESTORE = 'restore',
}

export enum OperationStatus {
  PENDING = 'pending',
  PROCESSING = 'processing',
  COMPLETED = 'completed',
  FAILED = 'failed',
}

export interface OperationTask {
  /** 操作ID */
  id: string;
  /** 操作类型 */
  type: OperationType;
  /** 目标技能 */
  targetSkill: string;
  /** 操作状态 */
  status: OperationStatus;
  /** 执行操作 */
  execute(): Promise<void>;
  /** 创建时间 */
  createdAt: Date;
  /** 开始时间 */
  startedAt?: Date;
  /** 完成时间 */
  completedAt?: Date;
  /** 错误信息 */
  error?: Error;
}

export class OperationQueue {
  private queue: OperationTask[] = [];
  private processing = false;

  async enqueue(task: OperationTask): Promise<void> {
    this.queue.push(task);
    logger.log(`[OperationQueue] 操作已入队: ${task.type} - ${task.targetSkill}`);

    if (!this.processing) {
      this.processQueue().catch((error) => {
        logger.error('[OperationQueue] Queue processing error:', error);
      });
    }
  }

  private dequeue(): OperationTask | null {
    return this.queue.shift() || null;
  }

  private async processQueue(): Promise<void> {
    this.processing = true;

    while (this.queue.length > 0) {
      const task = this.dequeue();
      if (!task) break;

      task.status = OperationStatus.PROCESSING;
      task.startedAt = new Date();

      try {
        logger.log(`[OperationQueue] 开始处理: ${task.type} - ${task.targetSkill}`);
        await task.execute();

        task.status = OperationStatus.COMPLETED;
        task.completedAt = new Date();
        logger.log(`[OperationQueue] 操作完成: ${task.type} - ${task.targetSkill}`);
      } catch (error: any) {
        task.status = OperationStatus.FAILED;
        task.completedAt = new Date();
        task.error = error;
        logger.error(`[OperationQueue] 操作失败: ${task.type} - ${task.targetSkill}`, error);
      }
    }

    this.processing = false;
  }

  getQueueStatus(): {
    length: number;
    processing: boolean;
    tasks: OperationTask[];
  } {
    return {
      length: this.queue.length,
      processing: this.processing,
      tasks: [...this.queue],
    };
  }

  clear(): void {
    this.queue = [];
    logger.log('[OperationQueue] 队列已清空');
  }
}