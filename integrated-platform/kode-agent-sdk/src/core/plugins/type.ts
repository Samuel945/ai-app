export type PluginCapability = 'fs' | 'bash' | 'http' | 'memory' | 'task' | 'custom';

export type PluginManifest = {
  id: string;
  name: string;
  description: string;
  version?: string;
  enabled?: boolean;
  keywords?: string[];
  capabilities?: PluginCapability[];
  commands?: string[];
  references?: string[];
  prompt?: string;
};

export type SelectedPlugin = PluginManifest & {
  score: number;
  reason: string;
};