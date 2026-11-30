import { expect, test } from '@playwright/test';

test('navigation adapts to viewport width without horizontal overflow', async ({ page }) => {
  await page.route('**/api/v1/**', async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith('/auth/anonymous')) {
      await route.fulfill({ json: { access_token: 'e2e-token', token_type: 'bearer', expires_in: 3600, user: { id: 'e2e-user' } } });
      return;
    }
    if (pathname.endsWith('/capabilities')) {
      await route.fulfill({ json: {
        inputs: [{ type: 'pdf', formats: ['PDF'], outputs: ['xlsx', 'txt', 'csv'], multipage: true, available: true }],
        outputs: [], ocr: { available: true, selected: 'MiniCPM' }, limits: { max_bytes: 10_000_000, max_pages: null },
        assistant: { enabled: true, model: 'qwen3.5:9b-q4_K_M', local: true },
        features: { source_imports: true, spreadsheet_input: true, automation_executor: true, desktop_host: false, runtime_mode: 'standalone' },
      } });
      return;
    }
    if (pathname.endsWith('/settings')) {
      await route.fulfill({ json: {
        auth_mode: 'optional', max_upload_bytes: 10_000_000, max_pages: null, runtime_mode: 'standalone',
        ocr_enabled: true, ocr_engine: 'MiniCPM', storage_backend: 'local',
        retention: { pdf_days: 7, xlsx_days: 30, audit_days: 90 }, engine_version: 'e2e', capabilities: {},
      } });
      return;
    }
    await route.fulfill({ json: { items: [], total: 0 } });
  });

  for (const width of [375, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /converta documentos em dados/i })).toBeVisible();
    const overflow = await page.evaluate(() => ({
      hasOverflow: document.documentElement.scrollWidth <= window.innerWidth,
      offenders: [...document.querySelectorAll<HTMLElement>('body *')]
        .map((element) => ({ tag: element.tagName, className: element.className, right: Math.round(element.getBoundingClientRect().right) }))
        .filter((element) => element.right > window.innerWidth + 1)
        .slice(0, 8),
    }));
    expect(overflow.hasOverflow, JSON.stringify(overflow.offenders)).toBe(true);
    if (width < 1024) {
      await page.getByRole('button', { name: /abrir navegação/i }).click();
      await expect(page.getByRole('dialog').getByRole('link', { name: 'Configurações' })).toBeVisible();
    } else {
      await expect(page.getByRole('navigation', { name: /principal/i })).toBeVisible();
    }
  }
});
