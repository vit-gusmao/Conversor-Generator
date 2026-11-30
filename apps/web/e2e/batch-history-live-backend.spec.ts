import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import { syntheticPdf } from './helpers/synthetic-pdf';
import { zipEntries } from './helpers/zip';

async function bytesFromPage(page: import('@playwright/test').Page, url: string): Promise<Buffer> {
  const encoded = await page.evaluate(async (path) => {
    const response = await fetch(path, { credentials: 'include' });
    if (!response.ok) throw new Error(`GET ${path} failed with ${response.status}`);
    const bytes = new Uint8Array(await response.arrayBuffer());
    let binary = '';
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary);
  }, url);
  return Buffer.from(encoded, 'base64');
}

async function waitForFieldExports(page: import('@playwright/test').Page, count: number): Promise<string[]> {
  const links = page.getByRole('link', { name: 'Abrir resultado' });
  await expect(links).toHaveCount(count, { timeout: 90_000 });
  const hrefs = await links.evaluateAll((items) => items.map((item) => (item as HTMLAnchorElement).href));
  const ids = hrefs.map((href) => new URL(href).pathname.match(/\/conversions\/([^/]+)\/result/)?.[1] ?? '');
  for (const id of ids) {
    const ready = await page.evaluate(async (conversionId) => {
      const deadline = Date.now() + 90_000;
      while (Date.now() < deadline) {
        const response = await fetch(`/api/v1/conversions/${encodeURIComponent(conversionId)}/exports`, { credentials: 'include' });
        if (response.ok) {
          const data = await response.json();
          if (data.items?.some((item: { format: string; publication_status: string }) =>
            item.format === 'fields_csv' && item.publication_status === 'approved')) return true;
        }
        await new Promise((resolve) => setTimeout(resolve, 400));
      }
      return false;
    }, id);
    expect(ready, `fields_csv should be approved for ${id}`).toBe(true);
  }
  return ids;
}

test('lote de três PDFs gera Excel único automático com uma linha por documento na ordem da fila', async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto('/');
  await page.getByLabel('Selecionar PDF ou imagem').setInputFiles([
    { name: 'ordem-01.pdf', mimeType: 'application/pdf', buffer: syntheticPdf(['Nome: Ana Silva', 'Cidade: Recife']) },
    { name: 'ordem-02.pdf', mimeType: 'application/pdf', buffer: syntheticPdf(['Nome: Bruno Costa', 'Cidade: Natal']) },
    { name: 'ordem-03.pdf', mimeType: 'application/pdf', buffer: syntheticPdf(['Nome: Carla Souza', 'Cidade: Manaus']) },
  ]);
  await expect(page.getByLabel('Gerar um único Excel ao final')).toBeVisible();
  await page.getByLabel('Gerar um único Excel ao final').check();
  await page.getByLabel('Uma linha por documento').check();
  await page.getByRole('button', { name: 'Enviar arquivos' }).click();
  await expect(page).toHaveURL(/\/batches\//);
  await expect(page.getByText('Concluído').first()).toBeVisible({ timeout: 90_000 });
  await waitForFieldExports(page, 3);

  const batchId = new URL(page.url()).pathname.split('/').at(-1)!;
  const bundleId = await page.evaluate(async (id) => {
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      const response = await fetch(`/api/v1/bundles?batch_id=${encodeURIComponent(id)}`, { credentials: 'include' });
      if (response.ok) {
        const data = await response.json();
        const item = data.items?.find((bundle: { kind: string; status: string }) =>
          bundle.kind === 'consolidated' && bundle.status === 'ready');
        if (item) return item.bundle_id as string;
      }
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
    return null;
  }, batchId);
  expect(bundleId).toBeTruthy();
  const workbook = zipEntries(await bytesFromPage(page, `/api/v1/bundles/${encodeURIComponent(bundleId!)}/download`));
  const xml = [...workbook.values()].map((entry) => entry.toString('utf8')).join('\n');
  const ana = xml.indexOf('Ana Silva');
  const bruno = xml.indexOf('Bruno Costa');
  const carla = xml.indexOf('Carla Souza');
  expect(ana).toBeGreaterThan(-1);
  expect(bruno).toBeGreaterThan(ana);
  expect(carla).toBeGreaterThan(bruno);
});

test('Histórico gera ZIP selecionado e bundle fica isolado por sessão anônima', async ({ page, browser }) => {
  test.setTimeout(150_000);
  await page.goto('/');
  await page.getByLabel('Selecionar PDF ou imagem').setInputFiles([
    { name: 'historico-ana.pdf', mimeType: 'application/pdf', buffer: syntheticPdf(['Nome: Ana Silva', 'Cidade: Recife']) },
    { name: 'historico-bruno.pdf', mimeType: 'application/pdf', buffer: syntheticPdf(['Nome: Bruno Costa', 'Cidade: Natal']) },
  ]);
  await page.getByRole('button', { name: 'Enviar arquivos' }).click();
  await expect(page).toHaveURL(/\/batches\//);
  await expect(page.getByText('Concluído').first()).toBeVisible({ timeout: 90_000 });
  await waitForFieldExports(page, 2);
  await page.goto('/history');
  await expect(page.getByLabel('Selecionar historico-ana.pdf')).toBeVisible({ timeout: 30_000 });
  await page.getByLabel('Selecionar historico-ana.pdf').check();
  await page.getByLabel('Selecionar historico-bruno.pdf').check();
  await expect(page.getByText('2 selecionadas')).toBeVisible();
  await page.getByRole('button', { name: 'Baixar' }).click();

  const bundleResponse = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/bundles$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('menuitem', { name: 'Campos (.csv)' }).click();
  const created = await bundleResponse;
  expect(created.status()).toBe(202);
  const bundleId = (await created.json()).bundle_id as string;
  await expect(page.getByText('Pacote pronto')).toBeVisible({ timeout: 60_000 });
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('status').getByRole('button', { name: 'Baixar' }).click();
  const download = await downloadPromise;
  const entries = zipEntries(await readFile(await download.path()));
  const csv = [...entries.entries()].filter(([name]) => name.toLowerCase().endsWith('.csv'));
  expect(csv).toHaveLength(2);
  const contents = csv.map(([, bytes]) => bytes.toString('utf8')).join('\n');
  expect(contents).toContain('Ana Silva');
  expect(contents).toContain('Bruno Costa');

  const otherContext = await browser.newContext();
  try {
    const otherPage = await otherContext.newPage();
    await otherPage.goto('/');
    const ownership = await otherPage.evaluate(async (id) => {
      const response = await fetch(`/api/v1/bundles/${encodeURIComponent(id)}`, { credentials: 'include' });
      return response.status;
    }, bundleId);
    expect(ownership).toBe(404);
  } finally {
    await otherContext.close();
  }
});
