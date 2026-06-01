import {
  JSONStore,
  AgentTemplateRegistry,
  ToolRegistry,
  SandboxFactory,
  builtin,
} from '@shareai-lab/kode-sdk';

import { spawn } from 'node:child_process';
import {
  access,
  mkdir,
  readFile,
  readdir,
  stat,
  writeFile,
} from 'node:fs/promises';
import { constants as fsConstants } from 'node:fs';
import { resolve, relative, join, dirname, sep } from 'node:path';

import { createDemoModelProvider } from './demo-model';

type PermissionLevel = 'read' | 'write' | 'execute' | 'vision';

type ToolDescriptor = {
  name: string;
  description: string;
  input_schema: Record<string, any>;
  exec: (input: any) => Promise<string>;
  toDescriptor: () => {
    name: string;
    description: string;
    input_schema: Record<string, any>;
  };
};

interface RuntimeSkillDefinition {
  name: string;
  description: string;
  tools: string[];
  triggers?: string[];
}

interface RuntimeConfigureContext {
  templates: AgentTemplateRegistry;
  permissionLevel: PermissionLevel;
  availableTools: string[];
  availableSkills: RuntimeSkillDefinition[];
  runtimeInfo: {
    rootDir: string;
    memoryDir: string;
    workspaceDir: string;
    visionEntryPoint: string;
    defectRunRoot: string;
    visionProjectRoot: string;
  };
}

function getPermissionLevel(): PermissionLevel {
  const raw = (process.env.AGENT_PERMISSION_MODE || 'vision').trim().toLowerCase();

  if (raw === 'readonly' || raw === 'read') return 'read';
  if (raw === 'write' || raw === 'execute' || raw === 'vision') return raw;

  return 'vision';
}

function createTool(
  name: string,
  description: string,
  input_schema: Record<string, any>,
  exec: (input: any) => Promise<string>
): ToolDescriptor {
  return {
    name,
    description,
    input_schema,
    exec,
    toDescriptor() {
      return {
        name,
        description,
        input_schema,
      };
    },
  };
}

function toPosixPath(p: string) {
  return p.replace(/\\/g, '/');
}

function escapeRegExp(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function globToRegExp(glob: string) {
  const posix = toPosixPath(glob.trim());
  let out = '^';

  for (let i = 0; i < posix.length; i += 1) {
    const ch = posix[i];

    if (ch === '*') {
      if (posix[i + 1] === '*') {
        out += '.*';
        i += 1;
      } else {
        out += '[^/]*';
      }
      continue;
    }

    if (ch === '?') {
      out += '.';
      continue;
    }

    out += escapeRegExp(ch);
  }

  out += '$';
  return new RegExp(out);
}

async function existsPath(p: string): Promise<boolean> {
  try {
    await access(p, fsConstants.F_OK);
    return true;
  } catch {
    return false;
  }
}

async function isDirectory(p: string): Promise<boolean> {
  try {
    const s = await stat(p);
    return s.isDirectory();
  } catch {
    return false;
  }
}

async function ensureInsideRoot(rootDir: string, targetPath: string) {
  const root = resolve(rootDir);
  const target = resolve(rootDir, targetPath || '.');
  const rel = relative(root, target);

  if (rel.startsWith('..') || rel === '..' || rel.includes(`..${sep}`)) {
    throw new Error(`路径越界：${targetPath}`);
  }

  return target;
}

async function walkDir(rootDir: string): Promise<string[]> {
  const results: string[] = [];

  async function walk(currentDir: string) {
    const entries = await readdir(currentDir, { withFileTypes: true });

    for (const entry of entries) {
      const abs = join(currentDir, entry.name);
      const rel = relative(rootDir, abs);
      results.push(toPosixPath(rel));

      if (entry.isDirectory()) {
        await walk(abs);
      }
    }
  }

  await walk(rootDir);
  return results;
}

function isProbablyTextFile(filePath: string) {
  const lower = filePath.toLowerCase();
  const binaryExts = [
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.ico',
    '.pdf', '.zip', '.7z', '.rar', '.tar', '.gz',
    '.exe', '.dll', '.so', '.dylib', '.bin',
    '.mp4', '.mov', '.avi', '.mkv',
  ];
  return !binaryExts.some((ext) => lower.endsWith(ext));
}

function runSpawn(
  command: string,
  args: string[],
  opts: { cwd: string; env: NodeJS.ProcessEnv; timeoutMs?: number; stdin?: string }
): Promise<{ stdout: string; stderr: string; exitCode: number }> {
  return new Promise((resolvePromise, rejectPromise) => {
    const child = spawn(command, args, {
      cwd: opts.cwd,
      env: opts.env,
      shell: false,
    });

    let stdout = '';
    let stderr = '';

    const timeoutMs = opts.timeoutMs ?? 300000;
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      rejectPromise(new Error(`命令超时（${timeoutMs}ms）`));
    }, timeoutMs);

    child.stdout?.on('data', (chunk) => {
      stdout += chunk.toString();
    });

    child.stderr?.on('data', (chunk) => {
      stderr += chunk.toString();
    });

    child.on('error', (error) => {
      clearTimeout(timer);
      rejectPromise(error);
    });

    child.on('close', (code) => {
      clearTimeout(timer);
      resolvePromise({
        stdout,
        stderr,
        exitCode: code ?? 0,
      });
    });

    if (opts.stdin) {
      child.stdin?.write(opts.stdin);
      child.stdin?.end();
    }
  });
}

function pwshQuote(s: string) {
  return `'${String(s).replace(/'/g, "''")}'`;
}

function splitWindowsCmd(cmd: string) {
  return cmd
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

async function readJsonFileSafe<T>(path: string, fallback: T): Promise<T> {
  try {
    const raw = await readFile(path, 'utf8');
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

async function writeJsonFileSafe(path: string, data: any) {
  await mkdir(dirname(path), { recursive: true });
  await writeFile(path, JSON.stringify(data, null, 2), 'utf8');
}

async function findLatestRunDirByScan(runRoot: string) {
  const root = resolve(runRoot);
  if (!(await existsPath(root))) {
    throw new Error(`run_root 不存在: ${runRoot}`);
  }

  const candidates = await readdir(root, { withFileTypes: true });
  const dirs = candidates
    .filter((x) => x.isDirectory())
    .map((x) => join(root, x.name));

  if (dirs.length === 0) {
    throw new Error(`run_root 下没有运行目录: ${runRoot}`);
  }

  const sorted = await Promise.all(
    dirs.map(async (d) => ({
      dir: d,
      mtime: (await stat(d)).mtimeMs,
    }))
  );
  sorted.sort((a, b) => b.mtime - a.mtime);

  for (const item of sorted) {
    const d = item.dir;
    const candidates2 = [
      join(d, 'agent', 'agent_result.json'),
      join(d, 'analytics', 'agent', 'agent_result.json'),
      join(d, 'agent_result.json'),
    ];
    for (const p of candidates2) {
      if (await existsPath(p)) {
        return d;
      }
    }
  }

  throw new Error(`run_root 下找不到可分析的运行目录: ${runRoot}`);
}

/**
 * 新增：视觉桥接 HTTP 工具
 */
function getVisionBridgeBaseUrl(): string {
  const raw = (process.env.VISION_BRIDGE_BASE_URL || 'http://127.0.0.1:8765').trim();
  return raw.replace(/\/+$/, '');
}

async function callVisionBridge(method: 'GET' | 'POST', path: string, body?: any): Promise<any> {
  const baseUrl = getVisionBridgeBaseUrl();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${cleanPath}`;

  const fetchFn = (globalThis as any).fetch;
  if (typeof fetchFn !== 'function') {
    throw new Error('当前运行环境不支持 fetch，无法调用 vision bridge');
  }

  const res = await fetchFn(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
    },
    body: method === 'GET' ? undefined : JSON.stringify(body ?? {}),
  });

  const text = await res.text();

  if (!res.ok) {
    throw new Error(`Vision bridge 请求失败: ${method} ${url} -> ${res.status} ${text}`);
  }

  try {
    return JSON.parse(text);
  } catch {
    return { raw: text };
  }
}

function createVisionBridgeTool(
  name: string,
  description: string,
  method: 'GET' | 'POST',
  input_schema: Record<string, any>,
  pathBuilder: (input: any) => string,
  bodyBuilder?: (input: any) => any
): ToolDescriptor {
  return createTool(
    name,
    description,
    input_schema,
    async (input: any) => {
      const path = pathBuilder(input);
      const body = bodyBuilder ? bodyBuilder(input) : undefined;
      const result = await callVisionBridge(method, path, body);
      return JSON.stringify(result, null, 2);
    }
  );
}

function createVisionBridgeLatestTool() {
  return createVisionBridgeTool(
    'vision_bridge_latest',
    '获取视觉系统最新一次运行信息（latest.json）。',
    'GET',
    {
      type: 'object',
      properties: {},
      additionalProperties: true,
    },
    () => '/latest'
  );
}

function createVisionBridgeCurrentTool() {
  return createVisionBridgeTool(
    'vision_bridge_current',
    '获取指定 run 的 current.json。',
    'GET',
    {
      type: 'object',
      properties: {
        runId: { type: 'string', description: '运行目录名，例如 2026_05_26_14_50_46' },
      },
      required: ['runId'],
      additionalProperties: true,
    },
    (input: any) => {
      const runId = String(input?.runId || '').trim();
      if (!runId) throw new Error('vision_bridge_current 需要 runId');
      return `/run/${encodeURIComponent(runId)}/current`;
    }
  );
}

function createVisionBridgeSummaryTool() {
  return createVisionBridgeTool(
    'vision_bridge_summary',
    '获取指定 run 的 analysis_report.json。',
    'GET',
    {
      type: 'object',
      properties: {
        runId: { type: 'string', description: '运行目录名，例如 2026_05_26_14_50_46' },
      },
      required: ['runId'],
      additionalProperties: true,
    },
    (input: any) => {
      const runId = String(input?.runId || '').trim();
      if (!runId) throw new Error('vision_bridge_summary 需要 runId');
      return `/run/${encodeURIComponent(runId)}/summary`;
    }
  );
}

function createVisionBridgeBundleTool() {
  return createVisionBridgeTool(
    'vision_bridge_bundle',
    '获取指定 run 的 agent_analysis_bundle.json。',
    'GET',
    {
      type: 'object',
      properties: {
        runId: { type: 'string', description: '运行目录名，例如 2026_05_26_14_50_46' },
      },
      required: ['runId'],
      additionalProperties: true,
    },
    (input: any) => {
      const runId = String(input?.runId || '').trim();
      if (!runId) throw new Error('vision_bridge_bundle 需要 runId');
      return `/run/${encodeURIComponent(runId)}/bundle`;
    }
  );
}

function createVisionBridgeChartsTool() {
  return createVisionBridgeTool(
    'vision_bridge_charts',
    '获取指定 run 的 charts 列表。',
    'GET',
    {
      type: 'object',
      properties: {
        runId: { type: 'string', description: '运行目录名，例如 2026_05_26_14_50_46' },
      },
      required: ['runId'],
      additionalProperties: true,
    },
    (input: any) => {
      const runId = String(input?.runId || '').trim();
      if (!runId) throw new Error('vision_bridge_charts 需要 runId');
      return `/run/${encodeURIComponent(runId)}/charts`;
    }
  );
}

function createVisionBridgeFilesTool() {
  return createVisionBridgeTool(
    'vision_bridge_files',
    '获取指定 run 的关键文件路径。',
    'GET',
    {
      type: 'object',
      properties: {
        runId: { type: 'string', description: '运行目录名，例如 2026_05_26_14_50_46' },
      },
      required: ['runId'],
      additionalProperties: true,
    },
    (input: any) => {
      const runId = String(input?.runId || '').trim();
      if (!runId) throw new Error('vision_bridge_files 需要 runId');
      return `/run/${encodeURIComponent(runId)}/files`;
    }
  );
}

function createVisionBridgeAskTool() {
  return createVisionBridgeTool(
    'vision_bridge_ask',
    '向视觉桥发送问题，返回结构化分析包。',
    'POST',
    {
      type: 'object',
      properties: {
        question: { type: 'string', description: '要问视觉系统的问题' },
        runId: { type: 'string', description: '可选：指定 runId；不填则默认 latest' },
        topN: { type: 'number', description: '可选：TopN', default: 20 },
      },
      required: ['question'],
      additionalProperties: true,
    },
    () => '/ask',
    (input: any) => ({
      question: String(input?.question || '').trim(),
      run_id: String(input?.runId || '').trim() || undefined,
      top_n: Number(input?.topN ?? 20),
    })
  );
}

function buildDefaultSkills(): RuntimeSkillDefinition[] {
  return [
    {
      name: 'repo_inspector',
      description: '用于扫描仓库、读取文件、查找代码结构。',
      tools: ['fs_glob', 'fs_read', 'fs_grep'],
      triggers: ['仓库', '结构', '文件', '代码', '目录', '项目'],
    },
    {
      name: 'code_editor',
      description: '用于修改代码、写文件、批量替换。',
      tools: ['fs_write', 'fs_edit', 'fs_multi_edit', 'bash_run'],
      triggers: ['修改', '修复', '重构', '写文件', '编辑代码'],
    },
    {
      name: 'vision_diagnoser',
      description: '用于调用视觉系统分析运行结果。',
      tools: ['vision_analyze', 'fs_read', 'fs_glob'],
      triggers: ['缺陷', 'OK/NG', '视觉', '工艺', '误判', '分析结果'],
    },
    {
      name: 'vision_bridge_http',
      description: '用于通过本地HTTP桥接访问Windows视觉系统结果。',
      tools: [
        'vision_bridge_latest',
        'vision_bridge_current',
        'vision_bridge_summary',
        'vision_bridge_bundle',
        'vision_bridge_charts',
        'vision_bridge_files',
        'vision_bridge_ask',
      ],
      triggers: [
        '视觉结果',
        'latest',
        'current',
        'bundle',
        'summary',
        'charts',
        '误判',
        'ROI',
        '分析报告',
      ],
    },
    {
      name: 'memory_manager',
      description: '用于读取和写入记忆、项目状态和用户偏好。',
      tools: ['memory_read', 'memory_write'],
      triggers: ['记忆', '历史', '偏好', '保存', '恢复'],
    },
    {
      name: 'mcp_bridge',
      description: '用于通过外部 MCP 入口连接第三方工具。',
      tools: ['mcp_call'],
      triggers: ['MCP', '外部工具', '插件', '连接第三方服务'],
    },
  ];
}

function buildDefaultSystemPrompt() {
  return [
    '你是一个工程型 Agent，负责对代码仓库、视觉分析结果和外部工具进行协同处理。',
    '',
    '工作原则：',
    '1. 先观察、再判断、再行动，不要猜测文件内容。',
    '2. 遇到仓库问题，优先使用 fs_glob / fs_read / fs_grep 扫描和定位。',
    '3. 遇到视觉分析问题，优先使用 vision_analyze 获取真实结果。',
    '4. 若要读取已生成的视觉结果，优先使用 vision_bridge_latest / vision_bridge_summary / vision_bridge_bundle。',
    '5. 遇到需要改代码的任务，先确认目标，再使用 fs_edit / fs_write / fs_multi_edit。',
    '6. 遇到需要执行命令的任务，使用 bash_run，但要控制风险。',
    '7. 遇到需要长期记忆的信息，写入 memory_read / memory_write 对应存储。',
    '8. 遇到外部系统扩展需求，使用 mcp_call 或返回需要配置的信息。',
    '',
    '输出要求：',
    '1. 先给结论，再给依据，再给下一步。',
    '2. 语言保持中文，尽量简洁但要可执行。',
    '3. 如果信息不足，先请求补充或调用工具，不要臆断。',
    '',
    '视觉分析任务优先级：',
    '- 先找最近运行目录',
    '- 再读取分析结果文件',
    '- 再总结 OK/NG 分布、置信度、误判样本、ROI 异常、工艺建议',
    '',
    '仓库分析任务优先级：',
    '- 先列目录结构',
    '- 再读核心入口文件',
    '- 再总结项目能力和修改点',
  ].join('\n');
}

function createFsReadTool(rootDir: string) {
  return createTool(
    'fs_read',
    '读取仓库内文件内容。',
    {
      type: 'object',
      properties: {
        path: { type: 'string', description: '相对路径' },
        startLine: { type: 'number', description: '起始行号，从1开始' },
        endLine: { type: 'number', description: '结束行号，从1开始' },
      },
      required: ['path'],
      additionalProperties: true,
    },
    async (input: any) => {
      const path = String(input?.path || '').trim();
      const startLine = Math.max(1, Number(input?.startLine || 1));
      const endLine = Math.max(startLine, Number(input?.endLine || startLine + 300));

      const abs = await ensureInsideRoot(rootDir, path);
      const content = await readFile(abs, 'utf8');
      const lines = content.split(/\r?\n/);

      return JSON.stringify(
        {
          path: toPosixPath(relative(rootDir, abs)),
          startLine,
          endLine,
          totalLines: lines.length,
          content: lines.slice(startLine - 1, endLine).join('\n'),
        },
        null,
        2
      );
    }
  );
}

function createFsGlobTool(rootDir: string) {
  return createTool(
    'fs_glob',
    '在仓库内按 glob 规则搜索文件或目录。',
    {
      type: 'object',
      properties: {
        pattern: { type: 'string', description: 'glob 模式，如 **/*.ts、src/**/runtime.ts' },
        cwd: { type: 'string', description: '可选：相对起点目录' },
        includeDirs: { type: 'boolean', description: '是否包含目录', default: false },
        maxResults: { type: 'number', description: '最大返回数量', default: 200 },
      },
      required: ['pattern'],
      additionalProperties: true,
    },
    async (input: any) => {
      const pattern = String(input?.pattern || '').trim();
      const cwd = String(input?.cwd || '').trim();
      const includeDirs = Boolean(input?.includeDirs);
      const maxResults = Math.max(1, Number(input?.maxResults || 200));

      const baseDir = await ensureInsideRoot(rootDir, cwd || '.');
      const allEntries = await walkDir(baseDir);
      const re = globToRegExp(pattern);

      const results: string[] = [];
      for (const relPath of allEntries) {
        if (results.length >= maxResults) break;
        if (!re.test(relPath)) continue;

        if (!includeDirs) {
          const abs = resolve(rootDir, relPath);
          if (await isDirectory(abs)) continue;
        }

        results.push(relPath);
      }

      return JSON.stringify(
        {
          baseDir: toPosixPath(relative(rootDir, baseDir)),
          pattern,
          includeDirs,
          maxResults,
          results,
        },
        null,
        2
      );
    }
  );
}

function createFsGrepTool(rootDir: string) {
  return createTool(
    'fs_grep',
    '在仓库内递归搜索文本内容（字面包含匹配）。',
    {
      type: 'object',
      properties: {
        pattern: { type: 'string', description: '要搜索的文本' },
        cwd: { type: 'string', description: '可选：相对起点目录' },
        filePattern: { type: 'string', description: '可选：限制文件 glob，如 **/*.ts' },
        maxResults: { type: 'number', description: '最大返回数量', default: 100 },
      },
      required: ['pattern'],
      additionalProperties: true,
    },
    async (input: any) => {
      const pattern = String(input?.pattern || '').trim();
      const cwd = String(input?.cwd || '').trim();
      const filePattern = String(input?.filePattern || '**/*').trim();
      const maxResults = Math.max(1, Number(input?.maxResults || 100));

      const baseDir = await ensureInsideRoot(rootDir, cwd || '.');
      const allEntries = await walkDir(baseDir);
      const fileRe = globToRegExp(filePattern);

      const matchedFiles = allEntries.filter((p) => fileRe.test(p));
      const results: Array<{ path: string; line: number; text: string }> = [];

      for (const relPath of matchedFiles) {
        if (results.length >= maxResults) break;

        const abs = resolve(rootDir, relPath);
        if (!isProbablyTextFile(abs)) continue;

        let content = '';
        try {
          content = await readFile(abs, 'utf8');
        } catch {
          continue;
        }

        const lines = content.split(/\r?\n/);
        for (let i = 0; i < lines.length; i += 1) {
          if (lines[i].includes(pattern)) {
            results.push({
              path: toPosixPath(relPath),
              line: i + 1,
              text: lines[i],
            });
            if (results.length >= maxResults) break;
          }
        }
      }

      return JSON.stringify(
        {
          baseDir: toPosixPath(relative(rootDir, baseDir)),
          pattern,
          filePattern,
          maxResults,
          results,
        },
        null,
        2
      );
    }
  );
}

function createFsWriteTool(rootDir: string) {
  return createTool(
    'fs_write',
    '在仓库内写入文件。',
    {
      type: 'object',
      properties: {
        path: { type: 'string' },
        content: { type: 'string' },
      },
      required: ['path', 'content'],
      additionalProperties: true,
    },
    async (input: any) => {
      const path = String(input?.path || '').trim();
      const content = String(input?.content ?? '');

      const abs = await ensureInsideRoot(rootDir, path);
      await mkdir(dirname(abs), { recursive: true });
      await writeFile(abs, content, 'utf8');

      return JSON.stringify(
        {
          ok: true,
          path: toPosixPath(relative(rootDir, abs)),
          bytes: Buffer.byteLength(content, 'utf8'),
        },
        null,
        2
      );
    }
  );
}

function createFsEditTool(rootDir: string) {
  return createTool(
    'fs_edit',
    '在单个文件中进行一次字符串替换。',
    {
      type: 'object',
      properties: {
        path: { type: 'string' },
        find: { type: 'string' },
        replace: { type: 'string' },
      },
      required: ['path', 'find', 'replace'],
      additionalProperties: true,
    },
    async (input: any) => {
      const path = String(input?.path || '').trim();
      const find = String(input?.find ?? '');
      const replace = String(input?.replace ?? '');

      const abs = await ensureInsideRoot(rootDir, path);
      const content = await readFile(abs, 'utf8');

      if (!content.includes(find)) {
        throw new Error(`未找到要替换的内容：${find}`);
      }

      const next = content.replace(find, replace);
      await writeFile(abs, next, 'utf8');

      return JSON.stringify(
        {
          ok: true,
          path: toPosixPath(relative(rootDir, abs)),
          replaced: true,
        },
        null,
        2
      );
    }
  );
}

function createFsMultiEditTool(rootDir: string) {
  return createTool(
    'fs_multi_edit',
    '对一个或多个文件执行多次字符串替换。',
    {
      type: 'object',
      properties: {
        edits: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              path: { type: 'string' },
              find: { type: 'string' },
              replace: { type: 'string' },
            },
            required: ['path', 'find', 'replace'],
          },
        },
      },
      required: ['edits'],
      additionalProperties: true,
    },
    async (input: any) => {
      const edits = Array.isArray(input?.edits) ? input.edits : [];
      const results: Array<{ path: string; replaced: number }> = [];

      for (const edit of edits) {
        const path = String(edit?.path || '').trim();
        const find = String(edit?.find ?? '');
        const replace = String(edit?.replace ?? '');

        const abs = await ensureInsideRoot(rootDir, path);
        const content = await readFile(abs, 'utf8');
        const count = content.split(find).length - 1;

        if (count <= 0) {
          throw new Error(`文件中未找到要替换的内容：${path}`);
        }

        const next = content.split(find).join(replace);
        await writeFile(abs, next, 'utf8');

        results.push({
          path: toPosixPath(relative(rootDir, abs)),
          replaced: count,
        });
      }

      return JSON.stringify(
        {
          ok: true,
          results,
        },
        null,
        2
      );
    }
  );
}

function createBashRunTool(rootDir: string) {
  return createTool(
    'bash_run',
    '在仓库工作目录内执行命令。',
    {
      type: 'object',
      properties: {
        command: { type: 'string' },
        cwd: { type: 'string', description: '可选：相对工作目录' },
        timeoutMs: { type: 'number', default: 300000 },
      },
      required: ['command'],
      additionalProperties: true,
    },
    async (input: any) => {
      const command = String(input?.command || '').trim();
      const cwd = String(input?.cwd || '').trim();
      const timeoutMs = Number(input?.timeoutMs || 300000);

      const workDir = await ensureInsideRoot(rootDir, cwd || '.');
      const res = await runSpawn('bash', ['-lc', command], {
        cwd: workDir,
        env: process.env,
        timeoutMs,
      });

      return JSON.stringify(
        {
          ok: res.exitCode === 0,
          exitCode: res.exitCode,
          cwd: toPosixPath(relative(rootDir, workDir)),
          stdout: res.stdout,
          stderr: res.stderr,
        },
        null,
        2
      );
    }
  );
}

function createMemoryReadTool(memoryDir: string) {
  return createTool(
    'memory_read',
    '读取本地记忆存储。',
    {
      type: 'object',
      properties: {
        namespace: { type: 'string', default: 'session' },
        key: { type: 'string', description: '可选：只读取某个 key' },
      },
      additionalProperties: true,
    },
    async (input: any) => {
      const namespace = String(input?.namespace || 'session').trim();
      const key = String(input?.key || '').trim();

      const filePath = join(memoryDir, `${namespace}.json`);
      const data = await readJsonFileSafe<any>(filePath, {});

      const result = key ? data?.[key] : data;
      return JSON.stringify(
        {
          namespace,
          key: key || null,
          filePath: toPosixPath(relative(process.cwd(), filePath)),
          data: result,
        },
        null,
        2
      );
    }
  );
}

function createMemoryWriteTool(memoryDir: string) {
  return createTool(
    'memory_write',
    '写入本地记忆存储。',
    {
      type: 'object',
      properties: {
        namespace: { type: 'string', default: 'session' },
        key: { type: 'string' },
        value: {},
        merge: { type: 'boolean', default: true },
      },
      required: ['key', 'value'],
      additionalProperties: true,
    },
    async (input: any) => {
      const namespace = String(input?.namespace || 'session').trim();
      const key = String(input?.key || '').trim();
      const value = input?.value;
      const merge = Boolean(input?.merge ?? true);

      if (!key) {
        throw new Error('memory_write 需要 key');
      }

      const filePath = join(memoryDir, `${namespace}.json`);
      const current = await readJsonFileSafe<Record<string, any>>(filePath, {});

      const next = merge
        ? {
            ...current,
            [key]: value,
            updatedAt: new Date().toISOString(),
          }
        : {
            [key]: value,
            updatedAt: new Date().toISOString(),
          };

      await writeJsonFileSafe(filePath, next);

      return JSON.stringify(
        {
          ok: true,
          namespace,
          key,
          filePath: toPosixPath(relative(process.cwd(), filePath)),
        },
        null,
        2
      );
    }
  );
}

function createVisionAnalyzeTool(rootDir: string) {
  const description =
    '调用外部真实视觉系统分析运行目录。通过 Windows PowerShell 连接 E 盘上的视觉项目，不需要搬项目。';

  const input_schema = {
    type: 'object',
    properties: {
      question: { type: 'string', description: '要问视觉系统的问题' },
      runDir: { type: 'string', description: '指定一次运行目录，例如 E:\\\\defect_project\\\\gui_runs\\\\2026_05_25_11_48_00' },
      runRoot: { type: 'string', description: '运行根目录，例如 E:\\\\defect_project\\\\gui_runs' },
      extraArgs: {
        type: 'array',
        items: { type: 'string' },
        description: '可选：额外参数',
      },
    },
    required: ['question'],
    additionalProperties: true,
  } as const;

  return createTool('vision_analyze', description, input_schema as any, async (input: any) => {
    const question = String(input?.question ?? input?.prompt ?? '').trim();
    if (!question) {
      throw new Error('vision_analyze 需要 question');
    }

    const entrypoint = String(process.env.VISION_ENTRYPOINT || '').trim();
    if (!entrypoint) {
      throw new Error('请在 .env 中设置 VISION_ENTRYPOINT');
    }

    const runDir = String(input?.runDir || '').trim();
    const runRoot = String(input?.runRoot || process.env.DEFECT_RUN_ROOT || '').trim();

    const resultJson = resolve(process.cwd(), '.kode', 'vision_result.json');
    await mkdir(dirname(resultJson), { recursive: true });

    const env: NodeJS.ProcessEnv = {
      ...process.env,
      VISION_QUESTION: question,
      VISION_RESULT_JSON: resultJson,
      VISION_RUN_DIR: runDir,
      VISION_RUN_ROOT: runRoot,
      VISION_PROJECT_ROOT: String(process.env.VISION_PROJECT_ROOT || '').trim() || rootDir,
    };

    let finalRunDir = runDir;
    const effectiveRunRoot = runRoot || String(process.env.DEFECT_RUN_ROOT || '').trim();

    if (!finalRunDir && effectiveRunRoot) {
      try {
        if (process.platform !== 'win32') {
          finalRunDir = '';
        } else {
          finalRunDir = await findLatestRunDirByScan(effectiveRunRoot);
        }
      } catch {
        finalRunDir = '';
      }
    }

    const pyArgs = [
      '--question',
      question,
      '--result_json',
      resultJson,
    ];

    if (finalRunDir) {
      pyArgs.push('--run_dir', finalRunDir);
    } else if (effectiveRunRoot) {
      pyArgs.push('--run_root', effectiveRunRoot);
    }

    const extraArgs = Array.isArray(input?.extraArgs) ? input.extraArgs : [];
    for (const a of extraArgs) {
      pyArgs.push(String(a));
    }

    const powershell = process.env.VISION_POWERSHELL || 'powershell.exe';
    const pyCmd = process.env.VISION_WINDOWS_PYTHON_CMD || 'py -3';
    const pyParts = splitWindowsCmd(pyCmd).map((x) => pwshQuote(x));
    const command = `& ${pyParts.join(' ')} ${pwshQuote(entrypoint)} ${pyArgs
      .map((a) => pwshQuote(a))
      .join(' ')}`;

    const res = await runSpawn(
      powershell,
      ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', command],
      {
        cwd: process.cwd(),
        env,
        timeoutMs: 900000,
      }
    );

    let resultFile = '';
    try {
      resultFile = await readFile(resultJson, 'utf8');
    } catch {
      resultFile = '';
    }

    return JSON.stringify(
      {
        ok: res.exitCode === 0,
        exitCode: res.exitCode,
        question,
        entrypoint,
        runDir: finalRunDir,
        runRoot: effectiveRunRoot,
        resultJson,
        stdout: res.stdout,
        stderr: res.stderr,
        resultFile,
      },
      null,
      2
    );
  });
}

function createMcpCallTool() {
  return createTool(
    'mcp_call',
    '调用外部 MCP 适配命令（可配置）。',
    {
      type: 'object',
      properties: {
        command: { type: 'string', description: '要执行的 MCP 命令或适配器命令' },
        payload: { type: 'object', description: '要传递给 MCP 的 JSON 负载' },
        timeoutMs: { type: 'number', default: 300000 },
      },
      required: ['command'],
      additionalProperties: true,
    },
    async (input: any) => {
      const command = String(input?.command || '').trim();
      const payload = input?.payload ?? {};
      const timeoutMs = Number(input?.timeoutMs || 300000);

      if (!command) {
        throw new Error('mcp_call 需要 command');
      }

      const args = splitWindowsCmd(command);
      const executable = args.shift();
      if (!executable) {
        throw new Error('mcp_call 的 command 无法解析出可执行程序');
      }

      const res = await runSpawn(executable, args, {
        cwd: process.cwd(),
        env: {
          ...process.env,
          MCP_PAYLOAD_JSON: JSON.stringify(payload),
        },
        timeoutMs,
        stdin: JSON.stringify(payload),
      });

      return JSON.stringify(
        {
          ok: res.exitCode === 0,
          exitCode: res.exitCode,
          stdout: res.stdout,
          stderr: res.stderr,
        },
        null,
        2
      );
    }
  );
}

function registerTodoFallback(tools: ToolRegistry, availableTools: string[]) {
  const todoGroup = (builtin as any).todo as undefined | (() => any[]);
  if (typeof todoGroup === 'function') {
    const todoTools = todoGroup();
    for (const tool of todoTools) {
      tools.register(tool.name, () => tool);
      availableTools.push(tool.name);
    }
    return;
  }

  const memory: Array<{ id: string; text: string }> = [];

  const todoRead = createTool(
    'todo_read',
    '读取临时 todo 列表（fallback）',
    { type: 'object', properties: {}, additionalProperties: true },
    async () => JSON.stringify({ items: memory }, null, 2)
  );

  const todoWrite = createTool(
    'todo_write',
    '写入临时 todo 列表（fallback）',
    {
      type: 'object',
      properties: {
        text: { type: 'string' },
      },
      required: ['text'],
      additionalProperties: true,
    },
    async (input: any) => {
      const text = String(input?.text || '').trim();
      if (!text) throw new Error('todo_write 需要 text');
      memory.push({ id: String(Date.now()), text });
      return JSON.stringify({ ok: true, count: memory.length }, null, 2);
    }
  );

  tools.register(todoRead.name, () => todoRead as any);
  tools.register(todoWrite.name, () => todoWrite as any);
  availableTools.push(todoRead.name, todoWrite.name);
}

function ensureDefaultTemplate(templates: AgentTemplateRegistry) {
  const defaultId = 'vision-agent-default';

  if (templates.has(defaultId)) return;

  templates.register({
    id: defaultId,
    name: 'Vision Agent Default',
    desc: '支持仓库分析、视觉分析、文件编辑和记忆的默认模板',
    version: '1.0.0',
    systemPrompt: buildDefaultSystemPrompt(),
    tools: '*',
    permission: {
      mode: 'auto',
      allowTools: [
        'todo_read',
        'todo_write',
        'fs_read',
        'fs_glob',
        'fs_grep',
        'fs_write',
        'fs_edit',
        'fs_multi_edit',
        'bash_run',
        'vision_analyze',
        'vision_bridge_latest',
        'vision_bridge_current',
        'vision_bridge_summary',
        'vision_bridge_bundle',
        'vision_bridge_charts',
        'vision_bridge_files',
        'vision_bridge_ask',
        'memory_read',
        'memory_write',
        'mcp_call',
      ],
      metadata: {
        purpose: 'default-agent',
      },
    },
    runtime: {
      exposeThinking: true,
      retainThinking: true,
      multimodalContinuation: 'history',
      multimodalRetention: { keepRecent: 3 },
      todo: {
        enabled: true,
        reminderOnStart: false,
      },
      metadata: {
        createdBy: 'runtime.ts',
      },
    },
    metadata: {
      category: 'default',
      capabilities: ['repo-inspection', 'vision', 'memory', 'mcp', 'editing', 'vision-http'],
    },
  });
}

export function createRuntime(
  configure: (ctx: RuntimeConfigureContext) => void
) {
  const store = new JSONStore('./.kode');
  const templates = new AgentTemplateRegistry();
  const tools = new ToolRegistry();
  const sandboxFactory = new SandboxFactory();
  const permissionLevel = getPermissionLevel();
  const rootDir = process.cwd();

  const memoryDir = resolve(rootDir, '.kode', 'memory');
  const workspaceDir = resolve(rootDir, 'workspace');

  const visionEntryPoint = String(process.env.VISION_ENTRYPOINT || '').trim();
  const defectRunRoot = String(process.env.DEFECT_RUN_ROOT || '').trim();
  const visionProjectRoot = String(process.env.VISION_PROJECT_ROOT || '').trim() || rootDir;

  const availableTools: string[] = [];
  const availableSkills = buildDefaultSkills();

  const register = (tool: ToolDescriptor) => {
    tools.register(tool.name, () => tool as any);
    availableTools.push(tool.name);
  };

  registerTodoFallback(tools, availableTools);

  // 读权限工具
  register(createFsReadTool(rootDir));
  register(createFsGlobTool(rootDir));
  register(createFsGrepTool(rootDir));
  register(createMemoryReadTool(memoryDir));

  // 写权限工具
  if (permissionLevel === 'write' || permissionLevel === 'execute' || permissionLevel === 'vision') {
    register(createFsWriteTool(rootDir));
    register(createFsEditTool(rootDir));
    register(createFsMultiEditTool(rootDir));
    register(createMemoryWriteTool(memoryDir));
  }

  // 执行权限工具
  if (permissionLevel === 'execute' || permissionLevel === 'vision') {
    register(createBashRunTool(rootDir));
  }

  // 视觉权限工具
  if (permissionLevel === 'vision') {
    register(createVisionAnalyzeTool(rootDir));

    // 新增：本地 HTTP 视觉桥接工具
    register(createVisionBridgeLatestTool());
    register(createVisionBridgeCurrentTool());
    register(createVisionBridgeSummaryTool());
    register(createVisionBridgeBundleTool());
    register(createVisionBridgeChartsTool());
    register(createVisionBridgeFilesTool());
    register(createVisionBridgeAskTool());
  }

  // MCP 工具：默认也注册，但它是否真正可用由 env 和上层策略决定
  register(createMcpCallTool());

  ensureDefaultTemplate(templates);

  configure({
    templates,
    permissionLevel,
    availableTools,
    availableSkills,
    runtimeInfo: {
      rootDir,
      memoryDir,
      workspaceDir,
      visionEntryPoint,
      defectRunRoot,
      visionProjectRoot,
    },
  });

  return {
    store,
    templateRegistry: templates,
    toolRegistry: tools,
    sandboxFactory,
    modelFactory: () => createDemoModelProvider(),
  };
}