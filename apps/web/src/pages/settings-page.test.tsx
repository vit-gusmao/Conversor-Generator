import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { SettingsPage } from '@/pages/settings-page';

vi.mock('@/hooks/use-session', () => ({ useEnsureSession: vi.fn() }));
vi.mock('@/hooks/use-settings', () => ({
  useSettings: () => ({
    isPending: false,
    isError: false,
    data: {
      auth_mode: 'optional', max_upload_bytes: 1024, max_pages: null, runtime_mode: 'standalone',
      ocr_enabled: true, ocr_engine: 'MiniCPM', storage_backend: 'local',
      retention: { pdf_days: 7, xlsx_days: 30, audit_days: 90 }, engine_version: 'test', capabilities: {},
    },
  }),
}));
vi.mock('@/hooks/use-capabilities', () => ({
  useCapabilities: () => ({
    data: {
      inputs: [
        { type: 'pdf', formats: ['PDF'], outputs: ['xlsx', 'txt'], multipage: true, available: true },
        { type: 'spreadsheet', formats: ['XLSX', 'CSV'], outputs: ['xlsx', 'txt'], multipage: false, available: true },
      ],
      outputs: [{ format: 'xlsx', extension: '.xlsx', mime_type: '', description: 'Excel', available: true }],
      ocr: { available: true }, limits: { max_bytes: 1024, max_pages: null },
    },
    isError: false,
    refetch: vi.fn(),
  }),
}));

describe('SettingsPage capabilities', () => {
  it('shows no page cap and accepted formats published by the API', () => {
    render(<MemoryRouter><SettingsPage /></MemoryRouter>);
    expect(screen.getByText(/sem limite por documento/i)).toBeInTheDocument();
    expect(screen.getByText('PDF, XLSX, CSV')).toBeInTheDocument();
  });
});
