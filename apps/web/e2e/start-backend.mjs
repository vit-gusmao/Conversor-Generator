import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const converterDir = join(repoRoot, 'services/converter');
const dataRoot = process.env.CONVERTER_E2E_ROOT;
const python = process.env.CONVERTER_E2E_PYTHON;
const port = process.env.CONVERTER_E2E_API_PORT;

if (!dataRoot || !python || !port) {
  throw new Error('Playwright must provide E2E root, Python executable, and isolated API port.');
}
if (!existsSync(python)) {
  throw new Error(`Python executable not found: ${python}. Set CONVERTER_E2E_PYTHON.`);
}

for (const name of ['app-data', 'storage', 'work', 'logs', 'web-empty']) {
  mkdirSync(join(dataRoot, name), { recursive: true });
}

const database = join(dataRoot, 'app-data', 'converter.db').replaceAll('\\', '/');
const env = {
  ...process.env,
  APP_DATA_DIR: join(dataRoot, 'app-data'),
  CONVERTER_DATABASE_URL: `sqlite:///${database}`,
  STORAGE_LOCAL_ROOT: join(dataRoot, 'storage'),
  WORK_DIR: join(dataRoot, 'work'),
  LOG_DIR: join(dataRoot, 'logs'),
  WEB_DIST_DIR: join(dataRoot, 'web-empty'),
  CONVERTER_PORT: port,
  CONVERTER_QUEUE: 'inline',
  CONVERTER_WORKERS: '2',
  CONVERTER_OCR_ENABLED: 'false',
  OCR_VLM_ENABLED: 'true',
  OLLAMA_FAKE: '1',
  LAYOUT_BACKEND: 'fake',
  AUTOMATION_EXECUTOR_ENABLED: 'true',
  AUTOMATION_POLL_SECONDS: '0.5',
  RUNTIME_MODE: 'standalone',
  LOG_LEVEL: 'WARNING',
  CONVERTER_INTERNAL_TOKEN: 'playwright-isolated-only',
  UPLOAD_PART_BYTES: '65536',
};

const child = spawn(
  python,
  ['-m', 'uvicorn', 'tests.e2e_server:app', '--host', '127.0.0.1', '--port', port, '--log-level', 'warning'],
  { cwd: converterDir, env, stdio: 'inherit' },
);

let stopping = false;
function stop(signal = 'SIGTERM') {
  if (stopping) return;
  stopping = true;
  if (!child.killed) child.kill(signal);
}

process.on('SIGINT', () => stop('SIGINT'));
process.on('SIGTERM', () => stop('SIGTERM'));
child.on('close', (code, signal) => {
  if (process.env.CONVERTER_E2E_KEEP_DATA !== '1') {
    const resolved = resolve(dataRoot);
    if (dirname(resolved) === resolve(process.env.TEMP ?? process.env.TMP ?? '')) {
      try {
        rmSync(resolved, { recursive: true, force: true });
      } catch (error) {
        console.warn(`Could not remove isolated E2E data ${resolved}: ${error.message}`);
      }
    }
  }
  process.exitCode = code ?? (signal ? 1 : 0);
});
child.on('error', (error) => {
  console.error(`Could not start isolated converter backend: ${error.message}`);
  process.exitCode = 1;
});
