import { spawnSync } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

function seedHistory(ownerId: string): void {
  const dataRoot = process.env.CONVERTER_E2E_ROOT;
  const python = process.env.CONVERTER_E2E_PYTHON;
  if (!dataRoot || !python) throw new Error('Isolated E2E root/Python environment is unavailable.');
  const converterDir = resolve(fileURLToPath(new URL('../../../services/converter', import.meta.url)));
  const script = String.raw`
import sys
from datetime import UTC, datetime, timedelta
from models.db import PublicConversionRow, PublicDocumentRow, get_session_factory

owner_id = sys.argv[1]
now = datetime.now(UTC)
documents = []
conversions = []

def add(suffix, filename, origin, created_at):
    document_id = f"doc_{suffix}"
    documents.append(PublicDocumentRow(
        id=document_id, filename=filename, mime_type="application/pdf", size_bytes=1,
        sha256=(suffix.encode().hex() + "0" * 64)[:64],
        storage_key=f"documents/e2e/{suffix}.pdf", owner_id=owner_id, created_at=created_at,
    ))
    conversions.append(PublicConversionRow(
        id=f"conv_{suffix}", document_id=document_id, owner_id=owner_id,
        status="completed", quality="validated", progress=1.0, stage="finalize",
        origin=origin, created_at=created_at, updated_at=created_at,
    ))

for index in range(1002):
    add(f"history_upload_{index:04d}", f"history-upload-{index:04d}.pdf", "upload", now + timedelta(microseconds=index))
for index in range(25):
    add(f"history_source_{index:04d}", f"history-source-{index:04d}.pdf", "source_import", now - timedelta(days=1, microseconds=index))
for index in range(3):
    add(f"history_chat_{index:04d}", f"history-chat-{index:04d}.pdf", "chat_attachment", now - timedelta(days=2, microseconds=index))

session = get_session_factory()()
try:
    session.add_all(documents)
    session.flush()
    session.add_all(conversions)
    session.commit()
finally:
    session.close()
`;
  const appData = `${dataRoot}\\app-data`;
  const dbPath = `${appData}\\converter.db`.replaceAll('\\', '/');
  const result = spawnSync(python, ['-c', script, ownerId], {
    cwd: converterDir,
    encoding: 'utf8',
    env: {
      ...process.env,
      APP_DATA_DIR: appData,
      CONVERTER_DATABASE_URL: `sqlite:///${dbPath}`,
      STORAGE_LOCAL_ROOT: `${dataRoot}\\storage`,
      WORK_DIR: `${dataRoot}\\work`,
      LOG_DIR: `${dataRoot}\\logs`,
      RUNTIME_MODE: 'standalone',
    },
  });
  if (result.status !== 0) throw new Error(`Could not seed isolated history rows: ${result.error?.message || result.stderr || result.stdout || `exit=${result.status}`}`);
}

test('Histórico pagina, seleciona todos os resultados filtrados e informa o limite de 1.000', async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto('/');
  const ownerId = await page.evaluate(async () => {
    const response = await fetch('/api/v1/auth/me', { credentials: 'include' });
    if (!response.ok) throw new Error(`Session lookup failed: ${response.status}`);
    return (await response.json()).id as string;
  });
  seedHistory(ownerId);

  await page.goto('/history');
  await expect(page.getByText('1.027 no total')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Página 1 de 52')).toBeVisible();
  await page.getByLabel('Selecionar history-upload-1001.pdf').check();
  await page.getByRole('button', { name: 'Próxima' }).click();
  await expect(page.getByText('Página 2 de 52')).toBeVisible();
  await page.getByLabel('Selecionar history-upload-0981.pdf').check();
  await expect(page.getByText('2 selecionadas')).toBeVisible();

  const allUploadsResponse = page.waitForResponse((response) =>
    response.request().method() === 'GET' && new URL(response.url()).pathname.endsWith('/conversions')
      && new URL(response.url()).searchParams.get('ids_only') === 'true',
  );
  await page.getByRole('button', { name: /Selecionar todos os/ }).click();
  const uploads = await (await allUploadsResponse).json();
  expect(uploads.total).toBe(1_027);
  expect(uploads.ids).toHaveLength(1_000);
  expect(uploads.truncated).toBe(true);
  await expect(page.getByText('Seleção limitada a 1.000 conversões')).toBeVisible();
  await expect(page.getByText('1000 selecionadas')).toBeVisible();

  await page.getByRole('combobox', { name: 'Origem' }).click();
  await page.getByRole('option', { name: 'Fonte', exact: true }).click();
  await expect(page.getByText('25 no total')).toBeVisible();
  await expect(page.getByText('history-source-0000.pdf')).toBeVisible();
  await expect(page.getByText('history-upload-1001.pdf')).toHaveCount(0);
  const sourceIdsResponse = page.waitForResponse((response) =>
    response.request().method() === 'GET' && new URL(response.url()).searchParams.get('ids_only') === 'true',
  );
  await page.getByRole('button', { name: /Selecionar todos os/ }).click();
  const sourceIds = await (await sourceIdsResponse).json();
  expect(sourceIds.total).toBe(25);
  expect(sourceIds.ids).toHaveLength(25);
  expect(sourceIds.truncated).toBe(false);
  await expect(page.getByText('25 de 25 conversões selecionadas.')).toBeVisible();
  await expect(page.getByText('25 selecionadas')).toBeVisible();
});
