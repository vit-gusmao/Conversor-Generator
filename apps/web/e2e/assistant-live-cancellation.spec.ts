import { expect, test } from '@playwright/test';

test('assistant cancellation is visible and does not persist an interrupted answer as completed', async ({ page }) => {
  await page.goto('/assistant');
  await expect(page.getByRole('heading', { name: 'Pergunte aos seus documentos' })).toBeVisible();
  await expect(page.getByText('Disponível', { exact: true })).toBeVisible();

  const document = `${'Evidência longa para leitura em janelas.\n\n'.repeat(5_000)}Código: CANCEL-E2E-9173.`;
  await page.locator('form[aria-label="Escrever mensagem"] input[type="file"]').setInputFiles({
    name: 'long-cancel-evidence.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from(document, 'utf8'),
  });
  await expect(page.locator('[data-status="ready"]').filter({ hasText: 'long-cancel-evidence.txt' })).toBeVisible({ timeout: 15_000 });

  await page.getByRole('textbox', { name: 'Mensagem' }).fill('Encontre o código nesta evidência longa.');
  await page.getByRole('button', { name: 'Enviar' }).click();
  await expect(page.getByRole('status').filter({ hasText: /Lendo documentos/ })).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Parar' }).click();
  await expect(page.getByText('Cancelado', { exact: true }).first()).toBeVisible({ timeout: 10_000 });

  const conversation = page.getByRole('button', { name: /Encontre o código nesta evidência longa/ }).first();
  await expect(conversation).toBeVisible();
  await conversation.click();
  await expect(page.getByText('Cancelado', { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/Não encontrei evidência suficiente/)).toHaveCount(0);
});
