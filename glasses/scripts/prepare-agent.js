import './build-rtm.js';
import { copyFile, mkdir, readdir } from 'node:fs/promises';

const source = new URL('../src/', import.meta.url);
const target = new URL('../examples/agent/lib/agora-aiui/', import.meta.url);
await mkdir(target, { recursive: true });
// Studio retains app-local modules when rebuilding the glasses package.
for (const name of await readdir(source)) {
  if (name.endsWith('.js')) await copyFile(new URL(name, source), new URL(name, target));
}
await copyFile(new URL('../LICENSE', import.meta.url), new URL('LICENSE', target));
