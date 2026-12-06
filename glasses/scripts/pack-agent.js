import './prepare-agent.js';
import { execFileSync } from 'node:child_process';
import { cp, mkdir, mkdtemp, rm, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const app = fileURLToPath(new URL('../examples/agent/', import.meta.url));
const output = path.resolve(process.argv[2] || 'seoul-guide.aix');
const stage = await mkdtemp(path.join(tmpdir(), 'seoul-guide-'));
try {
  // Each build uses a fresh staging directory but shares the project's AIX identity.
  const identityDirectory = path.join(app, '.aix');
  await mkdir(identityDirectory, { recursive: true });
  await symlink(identityDirectory, path.join(stage, '.aix'), 'junction');
  for (const name of [
    'AGENTS.md',
    'app.js',
    'app.json',
    'package.json',
    'pages',
    'workers',
    'assets',
    'lib/agora-aiui',
    'lib/sightsos',
  ]) {
    await cp(path.join(app, name), path.join(stage, name), { recursive: true });
  }
  execFileSync(
    'uv',
    ['run', 'python', 'scripts/sight_sos.py', 'pack', path.join(stage, 'configuration.js')],
    {
      cwd: fileURLToPath(new URL('../', import.meta.url)),
      stdio: 'inherit',
    },
  );
  const cli = fileURLToPath(import.meta.resolve('@yodaos-pkg/aix-cli'));
  execFileSync(process.execPath, [cli, 'pack', stage, '-o', output, '-O'], { stdio: 'inherit' });
} finally {
  await rm(stage, { recursive: true, force: true });
}
