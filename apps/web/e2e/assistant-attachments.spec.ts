import { expect, test } from '@playwright/test';

const attachments = [
  { attachment_id: 'att-a', filename: 'a.txt', mime_type: 'text/plain', size_bytes: 3, kind: 'text', status: 'ready', conversion_id: null, error_code: null },
  { attachment_id: 'att-b', filename: 'b.txt', mime_type: 'text/plain', size_bytes: 3, kind: 'text', status: 'ready', conversion_id: null, error_code: null },
];

test('assistant accepts two dropped attachments and renders ready chips', async ({ page }) => {
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/auth/anonymous')) {
      await route.fulfill({ json: { access_token: 'e2e-token', token_type: 'bearer', expires_in: 3600, user: { id: 'e2e-user' } } }); return;
    }
    if (url.pathname.endsWith('/capabilities')) {
      await route.fulfill({ json: { assistant: { enabled: true, model: 'qwen3.5:9b-q4_K_M' }, features: { assistant: true } } }); return;
    }
    if (url.pathname.endsWith('/assistant/status')) {
      await route.fulfill({ json: { enabled: true, model: 'qwen3.5:9b-q4_K_M', available: true, loaded: false } }); return;
    }
    if (url.pathname.endsWith('/settings')) {
      await route.fulfill({ json: { auth_mode: 'optional', max_upload_bytes: 52_428_800, max_pages: null, runtime_mode: 'standalone', ocr_enabled: true, ocr_engine: 'MiniCPM', storage_backend: 'local', retention: { pdf_days: 7, xlsx_days: 30, audit_days: 90 }, engine_version: 'e2e', capabilities: {} } }); return;
    }
    if (url.pathname.endsWith('/chat/conversations') && route.request().method() === 'POST') {
      await route.fulfill({ status: 201, json: { conversation_id: 'chat-e2e', title: 'Nova conversa', collection_id: null, document_id: null, run_id: null, model: null } }); return;
    }
    if (url.pathname.endsWith('/chat/conversations')) { await route.fulfill({ json: { items: [], total: 0 } }); return; }
    if (url.pathname.endsWith('/chat-e2e/attachments') && route.request().method() === 'POST') { await route.fulfill({ status: 202, json: { items: attachments } }); return; }
    if (url.pathname.endsWith('/chat-e2e/attachments')) { await route.fulfill({ json: { items: attachments } }); return; }
    if (url.pathname.endsWith('/chat-e2e/documents')) { await route.fulfill({ json: { items: [] } }); return; }
    if (url.pathname.endsWith('/conversions')) { await route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 10 } }); return; }
    if (url.pathname.endsWith('/knowledge/collections')) { await route.fulfill({ json: { items: [], total: 0 } }); return; }
    await route.fulfill({ json: { items: [], total: 0 } });
  });

  await page.goto('/assistant');
  await expect(page.getByRole('form', { name: 'Escrever mensagem' })).toBeVisible();
  await page.evaluate(() => {
    const target = document.querySelector('form[aria-label="Escrever mensagem"]');
    if (!target) throw new Error('Chat composer not mounted');
    const transfer = new DataTransfer();
    transfer.items.add(new File(['uno'], 'a.txt', { type: 'text/plain' }));
    transfer.items.add(new File(['dois'], 'b.txt', { type: 'text/plain' }));
    target.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: transfer }));
    target.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }));
  });
  await expect(page.getByText('a.txt')).toBeVisible();
  await expect(page.getByText('b.txt')).toBeVisible();
  await expect(page.getByText('Pronto').first()).toBeVisible();
});
