import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { expect, test } from '@playwright/test';
import { syntheticPdf } from './helpers/synthetic-pdf';

function grantRoot(path: string, ownerId: string, writable = false): string {
  const dataRoot = process.env.CONVERTER_E2E_ROOT;
  const python = process.env.CONVERTER_E2E_PYTHON;
  if (!dataRoot || !python) throw new Error('Isolated E2E root/Python environment is unavailable.');
  const converterDir = resolve(process.cwd(), '../../services/converter');
  const appData = join(dataRoot, 'app-data');
  const dbPath = join(appData, 'converter.db').replaceAll('\\', '/');
  const args = ['-m', 'worker.cli', 'roots', 'grant', path, '--device', ownerId];
  if (writable) args.push('--write');
  const result = spawnSync(python, args, {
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
  });
  if (result.status !== 0) throw new Error(`Could not grant root: ${result.stderr || result.stdout}`);
  const rootId = result.stdout.match(/concedida\s+(root_[^\s]+)/)?.[1];
  if (!rootId) throw new Error(`CLI did not return a root id: ${result.stdout}`);
  return rootId;
}

test('automação percorre subpastas e grava XLSX espelhado mais CSV consolidado em raiz write', async ({ page }) => {
  test.setTimeout(180_000);
  const dataRoot = process.env.CONVERTER_E2E_ROOT;
  if (!dataRoot) throw new Error('Isolated E2E root is unavailable.');
  const sourceRoot = join(dataRoot, 'nested-source');
  const outputRoot = join(dataRoot, 'write-output');
  const pdfs = [
    ['2026', 'parte-a', 'a.pdf', ['Cliente: Ana', 'Cidade: Recife']],
    ['2026', 'parte-b', 'b.pdf', ['Cliente: Bruno', 'Cidade: Natal']],
    ['2026', 'parte-b', 'c.pdf', ['Cliente: Carla', 'Cidade: Manaus']],
  ] as const;
  for (const [year, folder, filename, lines] of pdfs) {
    const directory = join(sourceRoot, year, folder);
    mkdirSync(directory, { recursive: true });
    writeFileSync(join(directory, filename), syntheticPdf([...lines]));
  }
  mkdirSync(outputRoot, { recursive: true });

  await page.goto('/');
  const ownerId = await page.evaluate(async () => {
    const response = await fetch('/api/v1/auth/me', { credentials: 'include' });
    if (!response.ok) throw new Error(`Session lookup failed: ${response.status}`);
    return (await response.json()).id as string;
  });
  const sourceRootId = grantRoot(sourceRoot, ownerId);
  const writeRootId = grantRoot(outputRoot, ownerId, true);

  await page.goto('/automations/new');
  await page.getByLabel('Nome da automação').fill('Exportação aninhada E2E');
  await expect(page.getByLabel('Raiz autorizada').locator(`option[value="${sourceRootId}"]`)).toHaveCount(1);
  await page.getByLabel('Raiz autorizada').selectOption(sourceRootId);
  await expect(page.getByRole('button', { name: /2026/ })).toBeVisible();
  await page.getByRole('button', { name: /2026/ }).click();
  await page.getByRole('button', { name: 'Usar esta pasta' }).click();
  await page.getByRole('button', { name: 'Próximo' }).click();
  await page.getByLabel('Incluir subpastas').check();
  const validation = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/sources\/[^/]+\/validate$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('button', { name: 'Próximo' }).click();
  const preview = await (await validation).json();
  expect(preview.ok).toBe(true);
  expect(preview.total_files ?? preview.estimated_files).toBe(3);
  await expect(page.getByRole('heading', { name: 'Saída' })).toBeVisible();

  await page.getByLabel('Gerar um único Excel com todos os PDFs desta execução').check();
  await page.getByLabel('Formato do arquivo único').selectOption('csv');
  await page.getByLabel('Gravar resultados numa pasta concedida para escrita').check();
  const outputRootSelector = page.locator('select').filter({ has: page.locator(`option[value="${writeRootId}"]`) });
  await expect(outputRootSelector).toHaveCount(1);
  await outputRootSelector.selectOption(writeRootId);
  await page.getByLabel('Conflito de arquivo').selectOption('suffix');
  await page.getByRole('button', { name: 'Próximo' }).click();
  await page.getByLabel('Nome do agendamento').fill('Saída aninhada E2E');
  await page.getByLabel('Frequência').selectOption('once');
  await page.getByRole('button', { name: 'Criar automação' }).click();
  await expect(page).toHaveURL(/\/schedules\//);

  const scheduleId = new URL(page.url()).pathname.split('/').at(-1)!;
  const runRequest = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/run-now$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('button', { name: 'Executar agora' }).click();
  expect((await runRequest).status()).toBe(202);
  await expect(page.getByText('Concluída')).toBeVisible({ timeout: 90_000 });

  const report = await page.evaluate(async (id) => {
    const runs = await fetch(`/api/v1/schedules/${encodeURIComponent(id)}/runs`, { credentials: 'include' }).then((r) => r.json());
    const succeeded = runs.items?.find((run: { state: string }) => run.state === 'succeeded');
    if (!succeeded) throw new Error('No succeeded automation occurrence was found.');
    return succeeded.output_report as { status: string; files: Array<{ source: string; format: string; path: string; sha256: string }>; conflicts: unknown[] };
  }, scheduleId);
  expect(report.status).toBe('completed');
  expect(report.conflicts).toEqual([]);
  expect(report.files).toHaveLength(4);
  const individual = report.files.filter((file) => file.format === 'fields_xlsx');
  expect(individual).toHaveLength(3);
  expect(individual.some((file) => file.path.includes('parte-a'))).toBe(true);
  expect(individual.filter((file) => file.path.includes('parte-b'))).toHaveLength(2);
  const consolidated = report.files.find((file) => file.format === 'csv');
  expect(consolidated).toBeTruthy();
  for (const file of report.files) {
    expect(file.path.startsWith(outputRoot)).toBe(true);
    expect(existsSync(file.path)).toBe(true);
  }
  const csvContents = readFileSync(consolidated!.path, 'utf8');
  expect(csvContents).toContain('Ana');
  expect(csvContents).toContain('Bruno');
  expect(csvContents).toContain('Carla');
  expect(csvContents.trim().split(/\r?\n/)).toHaveLength(4);
});
