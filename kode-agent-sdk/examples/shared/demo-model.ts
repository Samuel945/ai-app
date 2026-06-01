import { OpenAIProvider } from '@shareai-lab/kode-sdk';

export function createDemoModelProvider() {
  const apiKey = process.env.DEEPSEEK_API_KEY;
  const baseURL = process.env.DEEPSEEK_BASE_URL || 'https://api.siliconflow.cn/v1';
  const modelId = process.env.DEEPSEEK_MODEL || 'deepseek-ai/DeepSeek-V4-Flash';

  if (!apiKey) {
    throw new Error('Missing DEEPSEEK_API_KEY in .env');
  }

  // 这个 SDK 版本只接受 3 个参数
  return new OpenAIProvider(apiKey, modelId, baseURL);
}