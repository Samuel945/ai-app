/**
 * Skills 模块统一导出
 *
 * 说明：
 * - 这是 skills 子系统的对外入口
 * - runtime / agent / prompt 装配层应该优先从这里拿能力
 * - 保持导出面稳定，后续便于扩展 skill、sandbox、operation queue、xml 输出等能力
 */

export { SkillsManager } from './manager';
export type { SkillMetadata, SkillContent, SandboxConfig, SkillInfo, SkillDetail, SkillFileTree, CreateSkillOptions, ArchivedSkillInfo } from './types';
export { generateSkillsMetadataXml } from './xml-generator';

export { SkillsManagementManager } from './management-manager';
export { OperationQueue, OperationType, OperationStatus } from './operation-queue';
export { SandboxFileManager } from './sandbox-file-manager';

export type {
  SkillInfo as ManagementSkillInfo,
  ArchivedSkillInfo as ManagementArchivedSkillInfo,
  SkillFileTree as ManagementSkillFileTree,
} from './types';