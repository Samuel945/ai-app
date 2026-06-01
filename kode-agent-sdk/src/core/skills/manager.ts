/**
 * Skills 管理器
 *
 * 设计原则 (UNIX哲学):
 * - 简洁: 只负责扫描和加载skills，不处理业务逻辑
 * - 模块化: 单一职责，易于测试和维护
 * - 热更新: 每次调用都重新扫描文件系统，确保数据最新
 */

import * as fs from 'fs/promises';
import * as path from 'path';
import type { SkillMetadata, SkillContent } from './types';
import { logger } from '../../utils/logger';

export class SkillsManager {
  private skillsDir: string;
  private cache: Map<string, SkillMetadata> = new Map();
  private allowedSkills?: string[];
  private skillsDisabled: boolean = false;

  constructor(skillsDir?: string, allowedSkills?: string[]) {
    const envSkillsDir = process.env.SKILLS_DIR;
    const defaultSkillsDir = path.join(process.cwd(), '.skills');

    this.skillsDir = path.resolve(
      skillsDir ||
      envSkillsDir ||
      defaultSkillsDir
    );

    if (allowedSkills && allowedSkills.length === 1 && allowedSkills[0] === '/*/') {
      this.skillsDisabled = true;
      this.allowedSkills = [];
      logger.log('[SkillsManager] Skills disabled (whitelist is "/*/")');
    } else if (allowedSkills && allowedSkills.length === 1 && allowedSkills[0] === '*') {
      this.allowedSkills = undefined;
      logger.log('[SkillsManager] Whitelist contains "*", loading all skills');
    } else {
      this.allowedSkills = allowedSkills;
    }

    logger.log(`[SkillsManager] Initialized with skills directory: ${this.skillsDir}`);
    if (this.skillsDisabled) {
      logger.log('[SkillsManager] Skills feature is disabled');
    } else if (this.allowedSkills) {
      logger.log(`[SkillsManager] Allowed skills whitelist: ${this.allowedSkills.join(', ')}`);
    }
  }

  /**
   * 扫描skills目录（支持热更新）
   * 每次调用时重新扫描，确保读取最新数据
   */
  async scan(): Promise<SkillMetadata[]> {
    if (this.skillsDisabled) {
      logger.log('[SkillsManager] Skills disabled, skipping scan');
      return [];
    }

    this.cache.clear();

    try {
      const exists = await this.fileExists(this.skillsDir);
      if (!exists) {
        logger.log(`[SkillsManager] Skills directory does not exist: ${this.skillsDir}`);
        return [];
      }

      logger.log(`[SkillsManager] Scanning directory: ${this.skillsDir}`);

      const entries = await this.scanDirectory(this.skillsDir);

      logger.log(`[SkillsManager] Found ${entries.length} candidate skill folder(s)`);

      for (const entry of entries) {
        const metadata = await this.parseSkillMetadata(entry.skillMdPath, entry.folderName);
        if (!metadata) {
          logger.warn(`[SkillsManager] Skipped invalid skill: ${entry.folderName} (${entry.skillMdPath})`);
          continue;
        }

        if (this.allowedSkills) {
          if (this.allowedSkills.includes(metadata.name)) {
            this.cache.set(metadata.name, metadata);
            logger.log(`[SkillsManager] Loaded allowed skill: ${metadata.name}`);
          } else {
            logger.log(`[SkillsManager] Skipping skill not in whitelist: ${metadata.name}`);
          }
        } else {
          this.cache.set(metadata.name, metadata);
          logger.log(`[SkillsManager] Loaded skill: ${metadata.name}`);
        }
      }

      logger.log(`[SkillsManager] Scanned ${this.cache.size} skill(s)`);
      return Array.from(this.cache.values());
    } catch (error: any) {
      logger.error('[SkillsManager] Error scanning skills directory:', error?.message || error);
      return [];
    }
  }

  async getSkillsMetadata(): Promise<SkillMetadata[]> {
    return await this.scan();
  }

  async loadSkillContent(skillName: string): Promise<SkillContent | null> {
    await this.scan();

    const metadata = this.cache.get(skillName);
    if (!metadata) {
      logger.warn(`[SkillsManager] Skill not found in cache: ${skillName}`);
      return null;
    }

    try {
      const content = await fs.readFile(metadata.path, 'utf-8');

      const references = await this.listSubdirectory(metadata.baseDir, 'references');
      const scripts = await this.listSubdirectory(metadata.baseDir, 'scripts');
      const assets = await this.listSubdirectory(metadata.baseDir, 'assets');

      return {
        metadata,
        content,
        references,
        scripts,
        assets,
      };
    } catch (error: any) {
      logger.error('[SkillsManager] Error loading skill content:', error?.message || error);
      return null;
    }
  }

  /**
   * 递归扫描目录，查找所有SKILL.md
   */
  private async scanDirectory(dir: string): Promise<Array<{ skillMdPath: string; folderName: string }>> {
    const skills: Array<{ skillMdPath: string; folderName: string }> = [];

    try {
      const entries = await fs.readdir(dir, { withFileTypes: true });

      for (const entry of entries) {
        const fullPath = path.join(dir, entry.name);

        if (entry.isDirectory()) {
          const skillMdPath = path.join(fullPath, 'SKILL.md');
          if (await this.fileExists(skillMdPath)) {
            logger.log(`[SkillsManager] Found SKILL.md: ${skillMdPath}`);
            skills.push({ skillMdPath, folderName: entry.name });
          } else {
            const subSkills = await this.scanDirectory(fullPath);
            skills.push(...subSkills);
          }
        }
      }
    } catch (error: any) {
      logger.warn(`[SkillsManager] Error reading directory ${dir}: ${error?.message || error}`);
    }

    return skills;
  }

  /**
   * 解析SKILL.md，提取元数据
   * 兼容:
   * - LF / CRLF
   * - BOM
   * - frontmatter 前后空白
   */
  private async parseSkillMetadata(skillMdPath: string, folderName: string): Promise<SkillMetadata | null> {
    try {
      let content = await fs.readFile(skillMdPath, 'utf-8');

      // 去掉 BOM
      content = content.replace(/^\uFEFF/, '');

      // 更宽松的 frontmatter 解析：支持 CRLF / LF
      const match = content.match(/^---\s*\r?\n([\s\S]*?)\r?\n---\s*(?:\r?\n|$)/);
      if (!match) {
        logger.warn(`[SkillsManager] Invalid SKILL.md (missing YAML frontmatter): ${skillMdPath}`);
        return null;
      }

      const yaml = match[1];

      const nameMatch = yaml.match(/^name:\s*(.+)$/m);
      const descMatch = yaml.match(/^description:\s*(.+)$/m);

      if (!nameMatch) {
        logger.warn(`[SkillsManager] Invalid SKILL.md (missing name): ${skillMdPath}`);
        return null;
      }

      const name = nameMatch[1].trim().replace(/^['"]|['"]$/g, '');
      const description = descMatch ? descMatch[1].trim().replace(/^['"]|['"]$/g, '') : '';

      return {
        name: name || folderName,
        description,
        path: skillMdPath,
        baseDir: path.dirname(skillMdPath),
      };
    } catch (error: any) {
      logger.warn(`[SkillsManager] Error parsing ${skillMdPath}: ${error?.message || error}`);
      return null;
    }
  }

  /**
   * 列出子目录下的文件
   */
  private async listSubdirectory(baseDir: string, subdir: string): Promise<string[]> {
    const fullPath = path.join(baseDir, subdir);

    if (!(await this.fileExists(fullPath))) {
      return [];
    }

    const files: string[] = [];
    try {
      const entries = await fs.readdir(fullPath, { withFileTypes: true });

      for (const entry of entries) {
        if (entry.isFile()) {
          files.push(path.join(fullPath, entry.name));
        }
      }
    } catch (error: any) {
      logger.debug(`[SkillsManager] Subdirectory not accessible: ${fullPath}`);
    }

    return files;
  }

  /**
   * 检查文件是否存在
   */
  private async fileExists(filePath: string): Promise<boolean> {
    try {
      await fs.access(filePath);
      return true;
    } catch {
      return false;
    }
  }
}