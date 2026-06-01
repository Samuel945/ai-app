function normalizeText(text: string): string {
  return text
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

function compactClause(text: string): string {
  const firstClause = text.split(/[。！？!?；;\n]/)[0]?.trim() ?? '';
  return firstClause;
}

function findFilePath(text: string): string | null {
  const candidates = [
    /([A-Za-z0-9._/-]+\.(ts|tsx|js|jsx|mjs|cjs|json|md|txt|py|sh|yml|yaml|toml|xml|html|css|scss|less))/i,
    /(examples\/[A-Za-z0-9._/-]+\.(ts|tsx|js|jsx|mjs|cjs|json|md|txt|py|sh|yml|yaml|toml|xml|html|css|scss|less))/i,
    /([A-Za-z0-9._/-]+\/[A-Za-z0-9._/-]+\.(ts|tsx|js|jsx|mjs|cjs|json|md|txt|py|sh|yml|yaml|toml|xml|html|css|scss|less))/i,
  ];

  for (const re of candidates) {
    const match = text.match(re);
    if (match?.[1]) return match[1];
  }

  return null;
}

export function extractActiveGoal(userInput: string, currentGoal = ''): string {
  const raw = userInput.trim();
  const q = normalizeText(raw);

  if (!q) return currentGoal;

  const filePath = findFilePath(raw);

  // 1) 明确任务优先
  if (q.includes('skills') || q.includes('skill')) {
    if (q.includes('相关')) return '分析 skills 相关内容';
    if (q.includes('发现')) return '发现并整理可用 skills';
    return '处理 skills 相关任务';
  }

  if (q.includes('memory') || q.includes('记忆') || q.includes('保存')) {
    return '记录/保存用户偏好或记忆';
  }

  if (q.includes('上下文') || q.includes('context')) {
    return '管理对话上下文';
  }

  if (
    q.includes('仓库') ||
    q.includes('目录') ||
    q.includes('结构') ||
    q.includes('根目录') ||
    q.includes('项目')
  ) {
    if (q.includes('分析') || q.includes('列出') || q.includes('查看')) {
      return '分析仓库结构';
    }
    return '浏览仓库结构';
  }

  if (
    q.includes('读取') ||
    q.includes('查看文件') ||
    q.includes('总结文件') ||
    q.includes('分析文件') ||
    q.includes('总结它的职责') ||
    q.includes('总结其职责')
  ) {
    if (filePath) return `读取并总结文件：${filePath}`;
    return '读取并总结文件';
  }

  if (q.includes('继续') || q.includes('接着') || q.includes('延续') || q.includes('沿用')) {
    if (currentGoal) return currentGoal;
  }

  // 2) 兜底：提取一句短目标
  const clause = compactClause(raw);
  if (clause) {
    return clause.length > 40 ? `任务：${clause.slice(0, 40)}...` : `任务：${clause}`;
  }

  return currentGoal;
}

export function extractFacts(userInput: string): string[] {
  const facts: string[] = [];
  const q = normalizeText(userInput);

  if (q.includes('中文回答') || q.includes('用中文')) {
    facts.push('用户偏好：中文回答');
  }

  if (
    q.includes('先结论后步骤') ||
    q.includes('先结论再步骤') ||
    q.includes('先给结论再给步骤') ||
    q.includes('先结论')
  ) {
    facts.push('用户偏好：先结论后步骤');
  }

  if (q.includes('skills') || q.includes('skill')) {
    facts.push('当前关注：skills 相关内容');
  }

  if (q.includes('仓库根目录') || q.includes('根目录')) {
    facts.push('当前范围：仓库根目录');
  }

  const filePath = findFilePath(userInput);
  if (filePath) {
    facts.push(`当前文件：${filePath}`);
  }

  return facts;
}