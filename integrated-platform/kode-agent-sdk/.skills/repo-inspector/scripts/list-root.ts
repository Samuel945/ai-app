import * as fs from 'fs/promises';
import * as path from 'path';

async function main() {
  const root = process.cwd();
  const entries = await fs.readdir(root, { withFileTypes: true });

  console.log('Root entries:');
  for (const entry of entries) {
    const type = entry.isDirectory() ? 'dir' : 'file';
    console.log(`${type}\t${entry.name}`);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});