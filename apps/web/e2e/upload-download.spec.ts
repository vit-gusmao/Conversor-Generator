import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import { syntheticPdf } from './helpers/synthetic-pdf';
import { zipEntries } from './helpers/zip';

async function downloadMenuItem(page, label: RegExp) {
  await page.getByRole('button', { name: 'Baixar resultados' }).click();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('menuitem', { name: label }).click();
  return downloadPromise;
}

async function generateThenDownload(page, label: RegExp, format: string) {
  await page.getByRole('button', { name: 'Baixar resultados' }).click();
  const downloadPromise = page.waitForEvent('download');
  const creation = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/exports$/.test(new URL(response.url()).pathname),
    { timeout: 10_000 },
  ).catch(() => null);
  await page.getByRole('menuitem', { name: label }).click();
  const download = await downloadPromise;
  const created = await creation;
  if (created) {
    expect(created.status()).toBe(201);
    await expect(page.getByText(`Exportação ${format.toUpperCase()} criada`)).toBeVisible();
  }
  return download;
}

test('PDF sintético percorre upload real e baixa formatos com conteúdo extraído', async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto('/');
  await page.getByLabel('Selecionar PDF ou imagem').setInputFiles({
    name: 'cadastro-ana.pdf',
    mimeType: 'application/pdf',
    buffer: syntheticPdf(['Nome: Ana Silva', 'Cidade: Recife']),
  });
  await page.getByRole('button', { name: 'Enviar arquivos' }).click();
  await expect(page).toHaveURL(/\/batches\//);

  const openResult = page.getByRole('link', { name: 'Abrir resultado' });
  await expect(openResult).toBeVisible({ timeout: 60_000 });
  await openResult.click();
  await expect(page.getByRole('heading', { name: 'cadastro-ana.pdf' })).toBeVisible();

  const csvDownload = await generateThenDownload(page, /Campos \(\.csv\)/, 'fields_csv');
  const csv = await readFile(await csvDownload.path(), 'utf8');
  expect(csv).toContain('Nome');
  expect(csv).toContain('Ana Silva');
  expect(csv).toContain('Recife');

  const fieldsWorkbookDownload = await generateThenDownload(
    page,
    /Planilha de campos \(\.xlsx\)/,
    'fields_xlsx',
  );
  const fieldsWorkbook = await readFile(await fieldsWorkbookDownload.path());
  const fieldsContents = [...zipEntries(fieldsWorkbook).values()].map((entry) => entry.toString('utf8')).join('\n');
  expect(fieldsContents).toContain('Ana Silva');
  expect(fieldsContents).toContain('Recife');

  const txtDownload = await generateThenDownload(page, /Texto \(\.txt\)/, 'txt');
  const txt = await readFile(await txtDownload.path(), 'utf8');
  expect(txt).toContain('Nome: Ana Silva');
  expect(txt).toContain('Cidade: Recife');

  const workbookDownload = await downloadMenuItem(page, /Excel completo \(\.xlsx\)/);
  const workbook = await readFile(await workbookDownload.path());
  expect(workbook.subarray(0, 4).toString('hex')).toBe('504b0304');
  const workbookContents = [...zipEntries(workbook).values()].map((entry) => entry.toString('utf8')).join('\n');
  expect(workbookContents).toContain('Ana Silva');
});

test('lote com PDFs sintéticos gera ZIP real com os artefatos de cada conversão', async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto('/');
  await page.getByLabel('Selecionar PDF ou imagem').setInputFiles([
    {
      name: 'lote-ana.pdf',
      mimeType: 'application/pdf',
      buffer: syntheticPdf(['Nome: Ana Silva', 'Cidade: Recife']),
    },
    {
      name: 'lote-bruno.pdf',
      mimeType: 'application/pdf',
      buffer: syntheticPdf(['Nome: Bruno Costa', 'Cidade: Natal']),
    },
  ]);
  await page.getByRole('button', { name: 'Enviar arquivos' }).click();
  await expect(page).toHaveURL(/\/batches\//);
  await expect(page.getByRole('heading', { name: 'Acompanhe o lote' })).toBeVisible();
  await expect(page.getByText('Concluído').first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('lote-ana.pdf')).toBeVisible();
  await expect(page.getByText('lote-bruno.pdf')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Abrir resultado' })).toHaveCount(2, { timeout: 60_000 });

  const batchUrl = page.url();
  const resultHrefs = await page.getByRole('link', { name: 'Abrir resultado' }).evaluateAll((links) =>
    links.map((link) => (link as HTMLAnchorElement).href),
  );
  expect(resultHrefs).toHaveLength(2);
  for (const resultHref of resultHrefs) {
    await page.goto(resultHref);
    const conversionId = new URL(resultHref).pathname.match(/\/conversions\/([^/]+)\/result/)?.[1];
    expect(conversionId).toBeTruthy();
    const hasFieldsCsv = await page.evaluate(async (id) => {
      const deadline = Date.now() + 60_000;
      while (Date.now() < deadline) {
        const response = await fetch(`/api/v1/conversions/${encodeURIComponent(id!)}/exports`, {
          credentials: 'include',
        });
        if (response.ok) {
          const data = await response.json();
          if (data.items?.some((item: { format: string; publication_status: string }) =>
            item.format === 'fields_csv' && item.publication_status === 'approved')) return true;
        }
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      return false;
    }, conversionId);
    expect(hasFieldsCsv).toBe(true);
    await page.goto(batchUrl);
  }

  const bundleCreated = page.waitForResponse((response) =>
    response.request().method() === 'POST' && /\/bundles$/.test(new URL(response.url()).pathname),
  );
  await page.getByRole('button', { name: 'Baixar tudo' }).click();
  await page.getByRole('menuitem', { name: 'Arquivos de campos' }).click();
  expect((await bundleCreated).status()).toBe(202);
  await expect(page.getByText('Pacote pronto')).toBeVisible({ timeout: 60_000 });
  const download = page.waitForEvent('download', { timeout: 60_000 });
  await page.getByRole('status').getByRole('button', { name: 'Baixar' }).click();
  const zip = await download;
  const entries = zipEntries(await readFile(await zip.path()));
  const csvEntries = [...entries.entries()].filter(([name]) => name.toLowerCase().endsWith('.csv'));
  expect(csvEntries).toHaveLength(2);
  const contents = csvEntries.map(([, data]) => data.toString('utf8')).join('\n');
  expect(contents).toContain('Ana Silva');
  expect(contents).toContain('Bruno Costa');
  expect(contents).toContain('Recife');
  expect(contents).toContain('Natal');

  await page.reload();
  await expect(page.getByText('Pacote pronto')).toBeVisible();
  const refreshedDownload = page.waitForEvent('download');
  await page.getByRole('status').getByRole('button', { name: 'Baixar' }).click();
  const refreshedZip = await readFile(await (await refreshedDownload).path());
  expect(refreshedZip.subarray(0, 4).toString('hex')).toBe('504b0304');
});
