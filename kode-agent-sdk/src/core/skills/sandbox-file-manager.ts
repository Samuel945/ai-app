/**
 * Sandbox文件管理器模块
 *
 * 设计原则 (UNIX哲学):
 * - 简洁: 只负责sandbox中的文件操作
 * - 模块化: 独立的文件操作逻辑
 * - 安全: 强制边界控制，确保只能访问技能目录内文件
 */

import * as os from 'os';
import * as path from 'path';
import * as fs from 'fs/promises';
import type { Sandbox } from '../../infra/sandbox';
import { SandboxFactory } from '../../infra/sandbox-factory';

export interface SkillFileTree {
  name: string;
  type: 'file' | 'dir';
  path: string;
  size?: number;
  modifiedTime?: string;
  children?: SkillFileTree[];
}

export class SandboxFileManager {
  constructor(private sandboxFactory: SandboxFactory) {}

  async readFile(skillBaseDir: string, relativePath: string): Promise<string> {
    const sandbox = this.createSkillSandbox(skillBaseDir);
    return await sandbox.fs.read(relativePath);
  }

  async writeFile(skillBaseDir: string, relativePath: string, content: string): Promise<void> {
    const sandbox = this.createSkillSandbox(skillBaseDir);
    await sandbox.fs.write(relativePath, content);
  }

  async deleteFile(skillBaseDir: string, relativePath: string): Promise<void> {
    const sandbox = this.createSkillSandbox(skillBaseDir);
    const cmd = this.getDeleteCommand(relativePath);
    await sandbox.exec(cmd, { timeoutMs: 5000 } as any);
  }

  async listFiles(skillBaseDir: string, relativePath: string = '.'): Promise<SkillFileTree> {
    const sandbox = this.createSkillSandbox(skillBaseDir);

    const pattern = path.posix.join(relativePath.replace(/\\/g, '/'), '**/*');
    const files = await sandbox.fs.glob(pattern, { absolute: true } as any);

    return this.buildFileTreeFromFs(skillBaseDir, relativePath, files);
  }

  async createDir(skillBaseDir: string, relativePath: string): Promise<void> {
    const sandbox = this.createSkillSandbox(skillBaseDir);
    const tempFile = path.posix.join(relativePath.replace(/\\/g, '/'), '.gitkeep');
    await sandbox.fs.write(tempFile, '');
  }

  private createSkillSandbox(skillBaseDir: string): Sandbox {
    const config = {
      kind: 'local' as const,
      workDir: skillBaseDir,
      baseDir: skillBaseDir,
      enforceBoundary: true,
      allowPaths: [],
    };

    return this.sandboxFactory.create(config as any);
  }

  private getDeleteCommand(filePath: string): string {
    const platform = os.platform();
    if (platform === 'win32') {
      return `del /F /Q "${filePath}"`;
    }
    return `rm -f "${filePath}"`;
  }

  private async buildFileTreeFromFs(
    basePath: string,
    relativePath: string,
    _files: string[]
  ): Promise<SkillFileTree> {
    const targetRoot = path.resolve(basePath, relativePath);

    const stat = await fs.stat(targetRoot);
    const rootName = path.basename(targetRoot);

    const buildNode = async (fullPath: string): Promise<SkillFileTree> => {
      const s = await fs.stat(fullPath);
      const name = path.basename(fullPath);
      const rel = path.relative(basePath, fullPath).replace(/\\/g, '/');

      const node: SkillFileTree = {
        name,
        type: s.isDirectory() ? 'dir' : 'file',
        path: rel,
        size: s.size,
        modifiedTime: s.mtime.toISOString(),
      };

      if (s.isDirectory()) {
        const entries = await fs.readdir(fullPath, { withFileTypes: true });
        const children: SkillFileTree[] = [];

        for (const entry of entries) {
          if (entry.name.startsWith('.')) continue;
          children.push(await buildNode(path.join(fullPath, entry.name)));
        }

        node.children = children.sort((a, b) => {
          if (a.type !== b.type) return a.type === 'dir' ? -1 : 1;
          return a.name.localeCompare(b.name);
        });
      }

      return node;
    };

    return {
      name: rootName,
      type: stat.isDirectory() ? 'dir' : 'file',
      path: path.relative(basePath, targetRoot).replace(/\\/g, '/'),
      size: stat.size,
      modifiedTime: stat.mtime.toISOString(),
      children: stat.isDirectory() ? (await buildNode(targetRoot)).children : undefined,
    };
  }
}