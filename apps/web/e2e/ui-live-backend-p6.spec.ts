import { expect, test } from '@playwright/test';

function syntheticMultiPagePdf(pageCount: number): Buffer {
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    `<< /Type /Pages /Kids [${Array.from({ length: pageCount }, (_, index) => `${4 + index * 2} 0 R`).join(' ')}] /Count ${pageCount} >>`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ];
  for (let index = 0; index < pageCount; index += 1) {
    const pageId = 4 + index * 2;
    const streamId = pageId + 1;
    const text = `BT /F1 12 Tf 72 740 Td (Synthetic cancellation page ${index + 1}: identifier CXL-${index + 1}) Tj ET`;
    objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${streamId} 0 R >>`);
    objects.push(`<< /Length ${Buffer.byteLength(text, 'ascii')} >>\nstream\n${text}\nendstream`);
  }
  let pdf = '%PDF-1.4\n';
  const offsets = [0];
  for (const [index, body] of objects.entries()) {
    offsets.push(Buffer.byteLength(pdf, 'ascii'));
    pdf += `${index + 1} 0 obj\n${body}\nendobj\n`;
  }
  const xrefOffset = Buffer.byteLength(pdf, 'ascii');
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets.slice(1)) pdf += `${offset.toString().padStart(10, '0')} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  return Buffer.from(pdf, 'ascii');
}

async function createConversionFromBrowser(page: import('@playwright/test').Page, file: Buffer) {
  return page.evaluate(async (base64) => {
    const stored = JSON.parse(localStorage.getItem('pdf2x.auth') ?? 'null') as { state?: { token?: string } } | null;
    const token = stored?.state?.token;
    const deviceId = localStorage.getItem('pdf2x.device_id');
    if (!token || !deviceId) throw new Error('Anonymous session was not initialized before conversion setup.');

    const bytes = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
    const body = new FormData();
    body.append('file', new File([bytes], 'synthetic-cancel-e2e.pdf', { type: 'application/pdf' }));
    const response = await fetch('/api/v1/conversions', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'x-device-id': deviceId, 'Idempotency-Key': crypto.randomUUID() },
      body,
    });
    return { status: response.status, body: await response.json() as { conversion_id?: string; error?: unknown } };
  }, file.toString('base64'));
}

test('conversion cancellation uses the real API and retains the application shell', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /converta documentos em dados/i })).toBeVisible();
  await page.waitForFunction(() => {
    const raw = localStorage.getItem('pdf2x.auth');
    if (!raw) return false;
    try { return Boolean((JSON.parse(raw) as { state?: { token?: string } }).state?.token); }
    catch { return false; }
  });

  const created = await createConversionFromBrowser(page, syntheticMultiPagePdf(180));
  expect(created.status, JSON.stringify(created.body)).toBe(202);
  expect(created.body.conversion_id).toBeTruthy();
  await page.goto(`/conversions/${created.body.conversion_id}`);
  await expect(page.getByRole('button', { name: 'Cancelar' })).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Cancelar' }).click();
  const cancellationResponse = page.waitForResponse((response) =>
    response.request().method() === 'POST'
      && response.url().endsWith(`/api/v1/conversions/${created.body.conversion_id}/cancel`),
  );
  await page.getByRole('dialog').getByRole('button', { name: 'Cancelar conversão' }).click();
  const cancellation = await (await cancellationResponse).json() as { status: string; progress: number; stage: string; error?: { code?: string } };
  expect(cancellation.status).toBe('cancelled');
  expect(cancellation.error?.code).toBe('CANCELLED');
  expect(cancellation.progress).toBe(1);
  expect(cancellation.stage).toBe('done');

  await expect(page.getByText('Cancelado', { exact: true }).first()).toBeVisible({ timeout: 20_000 });
  const persisted = await page.evaluate(async (conversionId) => {
    const stored = JSON.parse(localStorage.getItem('pdf2x.auth') ?? 'null') as { state?: { token?: string } } | null;
    const token = stored?.state?.token;
    const deviceId = localStorage.getItem('pdf2x.device_id');
    const response = await fetch(`/api/v1/conversions/${encodeURIComponent(conversionId)}`, {
      headers: { Authorization: `Bearer ${token}`, 'x-device-id': deviceId ?? '' },
    });
    return await response.json() as { status: string; progress: number; stage: string; error?: { code?: string } };
  }, created.body.conversion_id!);
  expect(persisted.status).toBe('cancelled');
  expect(persisted.error?.code).toBe('CANCELLED');
  expect(persisted.progress).toBe(1);
  expect(persisted.stage).toBe('done');
  await expect(page.getByRole('navigation', { name: /principal/i })).toBeVisible();
  await expect(page.getByRole('navigation', { name: /principal/i }).getByRole('link', { name: 'Histórico' })).toBeVisible();
});

test('a missing resource shows a useful error while application navigation remains usable', async ({ page }) => {
  await page.goto('/conversions/no-such-conversion');
  await expect(page.getByRole('alert').filter({ hasText: 'Conversão não encontrada' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: /principal/i })).toBeVisible();
  await expect(page.getByRole('navigation', { name: /principal/i }).getByRole('link', { name: 'Histórico' })).toBeVisible();
});

test('real navigation stays within mobile, tablet, and desktop viewport widths', async ({ page }) => {
  for (const width of [375, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /converta documentos em dados/i })).toBeVisible();
    const dimensions = await page.evaluate(() => ({ viewport: window.innerWidth, document: document.documentElement.scrollWidth }));
    expect(dimensions.document, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(dimensions.viewport);
    if (width < 1024) {
      await page.getByRole('button', { name: /abrir navegação/i }).click();
      await expect(page.getByRole('dialog').getByRole('link', { name: 'Configurações' })).toBeVisible();
    } else {
      await expect(page.getByRole('navigation', { name: /principal/i })).toBeVisible();
    }
  }
});
