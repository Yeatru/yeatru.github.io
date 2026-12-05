import { cpSync, existsSync, mkdirSync, rmSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = path.join(repoRoot, 'site');
const output = path.join(repoRoot, 'dist');

if (!existsSync(source) || !statSync(source).isDirectory()) {
  throw new Error('Missing site/ source directory.');
}
if (!output.startsWith(repoRoot + path.sep) || output === source) {
  throw new Error('Unsafe build output path.');
}

rmSync(output, { recursive: true, force: true });
mkdirSync(output, { recursive: true });
cpSync(source, output, { recursive: true, preserveTimestamps: true });

console.log('Built static site from site/ to dist/.');
