import { expect, test } from '@playwright/test';

test('assistant uploads a text attachment, answers from the backend, and renders its citation', async ({ page }) => {
  await page.goto('/assistant');
  await expect(page.getByRole('heading', { name: 'Pergunte aos seus documentos' })).toBeVisible();
  await expect(page.getByText('Disponível', { exact: true })).toBeVisible();

  await page.locator('form[aria-label="Escrever mensagem"] input[type="file"]').setInputFiles({
    name: 'assistant-live.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Código do pedido: E2E-4821. Valor total: R$ 318,40.', 'utf8'),
  });

  const attachment = page.locator('[data-status="ready"]').filter({ hasText: 'assistant-live.txt' });
  await expect(attachment).toBeVisible({ timeout: 15_000 });
  await expect(attachment).toContainText('Pronto');
  await page.getByRole('textbox', { name: 'Mensagem' }).fill('Qual é o código do pedido?');
  await expect(page.getByRole('button', { name: 'Enviar' })).toBeEnabled();
  await page.getByRole('button', { name: 'Enviar' }).click();
  await expect(page.getByText(/Resposta determinística \(fake\)/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/\[D1 p\.1\] · citação não verificada/)).toBeVisible();

  const conversation = page.getByRole('button', { name: /Qual é o código do pedido/ }).first();
  await expect(conversation).toBeVisible();
  await conversation.click();
  await expect(page.getByText(/Resposta determinística \(fake\)/)).toBeVisible();
  await expect(page.getByText(/\[D1 p\.1\] · citação não verificada/)).toBeVisible();
});

test('assistant refuses to send while attachment processing has failed and keeps navigation available', async ({ page }) => {
  await page.goto('/assistant');
  await expect(page.getByRole('heading', { name: 'Pergunte aos seus documentos' })).toBeVisible();
  await expect(page.getByText('Disponível', { exact: true })).toBeVisible();

  await page.locator('form[aria-label="Escrever mensagem"] input[type="file"]').setInputFiles({
    name: 'not-a-pdf.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('This is plain text with a PDF extension.', 'utf8'),
  });

  await expect(page.getByRole('alert').filter({ hasText: 'Falha recuperável' })).toContainText(/assinatura|arquivo|formato/i);
  await expect(page.getByRole('button', { name: 'Enviar' })).toBeDisabled();
  await expect(page.getByRole('navigation', { name: /principal/i })).toBeVisible();
});
