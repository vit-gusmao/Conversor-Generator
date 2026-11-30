import { spawnSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { syntheticPdf } from './helpers/synthetic-pdf';

function grantReadRoot(rootPath: string, ownerId: string): string {
  const dataRoot = process.env.CONVERTER_E2E_ROOT;
  const python = process.env.CONVERTER_E2E_PYTHON;
  if (!dataRoot || !python) throw new Error('Isolated E2E root/Python environment is unavailable.');
  const converterDir = resolve(process.cwd(), '../../services/converter');
  const appData = join(dataRoot, 'app-data');
  const dbPath = join(appData, 'converter.db').replaceAll('\\', '/');
  const result = spawnSync(
    python,
    ['-m', 'worker.cli', 'roots', 'grant', rootPath, '--device', ownerId],
    {
      cwd: converterDir,
      encoding: 'utf8',
      env: {
        ...process.env,
        APP_DATA_DIR: appData,
        CONVERTER_DATABASE_URL: `sqlite:///${dbPath}`,
        STORAGE_LOCAL_ROOT: join(dataRoot, 'storage'),
        WORK_DIR: join(dataRoot, 'work'),
        LOG_DIR: join(dataRoot, 'logs'),
        RUNTIME_MODE: 'standalone',
      },
    },
  );
  if (result.status !== 0) {
    throw new Error(`Could not grant the isolated source root: ${result.stderr || result.stdout}`);
  }
  const rootId = result.stdout.match(/concedida\s+(root_[^\s]+)/)?.[1];
  if (!rootId) throw new Error(`CLI did not return a root id: ${result.stdout}`);
  return rootId;
}

test('wizard browser cria automação e executa arquivo sintético no backend real', async ({ page }) => {
  test.setTimeout(120_000);
  const dataRoot = process.env.CONVERTER_E2E_ROOT;
  if (!dataRoot) throw new Error('Isolated E2E root is unavailable.');
  const sourceRoot = join(dataRoot, 'automation-source');
  mkdirSync(sourceRoot, { recursive: true });
  writeFileSync(join(sourceRoot, 'financeiro.pdf'), syntheticPdf(['Cliente: Acme', 'Total: 1250']));

  await page.goto('/automations');
  await expect(page.getByRole('heading', { name: 'Automações de pasta' })).toBeVisible();
  const userId = await page.evaluate(async () => {
    const response = await fetch('/api/v1/auth/me', { credentials: 'include' });
    if (!response.ok) throw new Error(`Session lookup failed: ${response.status}`);
    const user = await response.json();
    return user.id as string;
  });
  const rootId = grantReadRoot(sourceRoot, userId);

  await page.goto('/automations/new');
  await expect(page.getByRole('heading', { name: 'Nova automação de pasta' })).toBeVisible();
  await page.getByLabel('Nome da automação').fill('Automação E2E de documentos');
  await page.getByLabel('Raiz autorizada').selectOption(rootId);
  await page.getByRole('button', { name: 'Usar esta pasta' }).click();
  await page.getByRole('button', { name: 'Próximo' }).click();
  const validation = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/sources\/[^/]+\/validate$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('button', { name: 'Próximo' }).click();
  const preview = await (await validation).json();
  expect(preview.ok).toBe(true);
  expect(preview.total_files ?? preview.estimated_files).toBe(1);
  await page.getByRole('button', { name: 'Próximo' }).click();
  await page.getByLabel('Frequência').selectOption('once');
  await page.getByRole('button', { name: 'Criar automação' }).click();

  await expect(page).toHaveURL(/\/schedules\//);
  await expect(page.getByRole('heading', { name: 'Automação E2E de documentos' })).toBeVisible();
  const runRequest = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/run-now$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('button', { name: 'Executar agora' }).click();
  expect((await runRequest).status()).toBe(202);
  await expect(page.getByText('Concluída')).toBeVisible({ timeout: 60_000 });

  const scheduleId = new URL(page.url()).pathname.split('/').at(-1)!;
  const importInfo = await page.evaluate(async (id) => {
    const runs = await fetch(`/api/v1/schedules/${encodeURIComponent(id)}/runs`, { credentials: 'include' }).then((r) => r.json());
    const succeeded = runs.items?.find((run: { state: string }) => run.state === 'succeeded');
    if (!succeeded?.import_id) throw new Error('Successful automation run has no source import.');
    const imported = await fetch(`/api/v1/imports/${encodeURIComponent(succeeded.import_id)}/items`, { credentials: 'include' }).then((r) => r.json());
    const completed = imported.items?.find((item: { status: string; conversion_id: string | null }) => item.status === 'completed' && item.conversion_id);
    if (!completed) throw new Error('Automation import did not produce a completed conversion.');
    return { importId: succeeded.import_id as string, conversionId: completed.conversion_id as string };
  }, scheduleId);

  await page.goto(`/conversions/${encodeURIComponent(importInfo.conversionId)}/result`);
  await expect(page.getByRole('heading', { name: 'financeiro.pdf' })).toBeVisible();
  await page.getByRole('button', { name: 'Baixar resultados' }).click();
  const fieldsWorkbook = page.waitForEvent('download');
  await page.getByRole('menuitem', { name: /Planilha de campos \(\.xlsx\)/ }).click();
  const workbookBytes = await readFile(await (await fieldsWorkbook).path());
  expect(workbookBytes.subarray(0, 4).toString('hex')).toBe('504b0304');

  await page.goto(`/schedules/${encodeURIComponent(scheduleId)}`);
  const pause = page.waitForResponse((response) =>
    response.request().method() === 'POST' && new URL(response.url()).pathname.endsWith(`/schedules/${scheduleId}/pause`),
  );
  await page.getByRole('button', { name: 'Pausar' }).click();
  expect((await pause).ok()).toBe(true);
  await expect(page.getByRole('button', { name: 'Retomar' })).toBeVisible();
  const resume = page.waitForResponse((response) =>
    response.request().method() === 'POST' && new URL(response.url()).pathname.endsWith(`/schedules/${scheduleId}/resume`),
  );
  await page.getByRole('button', { name: 'Retomar' }).click();
  expect((await resume).ok()).toBe(true);
  await expect(page.getByRole('button', { name: 'Pausar' })).toBeVisible();
});
