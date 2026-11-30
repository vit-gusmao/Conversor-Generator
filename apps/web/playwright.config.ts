import { defineConfig, devices } from '@playwright/test';
import { createServer } from 'node:net';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

async function freePort(): Promise<number> {
  return new Promise((resolvePort, reject) => {
    const server = createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      if (!address || typeof address === 'string') {
        server.close();
        reject(new Error('Could not allocate a local E2E port'));
        return;
      }
      const port = address.port;
      server.close((error) => (error ? reject(error) : resolvePort(port)));
    });
  });
}

const webDir = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(webDir, '../..');
const converterDir = join(repoRoot, 'services/converter');
const e2eRoot = process.env.CONVERTER_E2E_ROOT ?? mkdtempSync(join(tmpdir(), 'cg-playwright-'));
process.env.CONVERTER_E2E_ROOT = e2eRoot;
const apiPort = Number(process.env.CONVERTER_E2E_API_PORT) || await freePort();
const webPort = Number(process.env.CONVERTER_E2E_WEB_PORT) || await freePort();
process.env.CONVERTER_E2E_API_PORT = String(apiPort);
process.env.CONVERTER_E2E_WEB_PORT = String(webPort);
const pythonExecutable = process.env.CONVERTER_E2E_PYTHON
  ?? join(converterDir, '.venv/Scripts/python.exe');

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  reporter: 'list',
  use: {
    baseURL: `http://127.0.0.1:${webPort}`,
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  webServer: [
    {
      command: 'node ./e2e/start-backend.mjs',
      cwd: webDir,
      url: `http://127.0.0.1:${apiPort}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        CONVERTER_E2E_ROOT: e2eRoot,
        CONVERTER_E2E_API_PORT: String(apiPort),
        CONVERTER_E2E_PYTHON: pythonExecutable,
      },
    },
    {
      command: `npm run dev -- --host 127.0.0.1 --port ${webPort} --strictPort`,
      cwd: webDir,
      url: `http://127.0.0.1:${webPort}`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { VITE_API_PROXY_TARGET: `http://127.0.0.1:${apiPort}` },
    },
  ],
});
