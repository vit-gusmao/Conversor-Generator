import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { BundleSummary } from '@pdf2x/contracts';

import { BundleProgressToast } from '@/components/bundles/bundle-progress-toast';

const { downloadBundle, activeBundleIds, untrackBundle, useBundles, toast, downloadBlob } = vi.hoisted(() => ({
  downloadBundle: vi.fn(),
  activeBundleIds: vi.fn(),
  untrackBundle: vi.fn(),
  useBundles: vi.fn(),
  toast: vi.fn(),
  downloadBlob: vi.fn(),
}));

vi.mock('@/hooks/use-bundles', () => ({ useBundles }));
vi.mock('@/services/bundles', () => ({ activeBundleIds, downloadBundle, untrackBundle }));
vi.mock('@/lib/download', () => ({ downloadBlob }));
vi.mock('@/stores/ui', () => ({ toast }));

const READY_BUNDLE: BundleSummary = {
  bundle_id: 'bundle-1',
  batch_id: null,
  formats: ['xlsx'],
  consolidated_format: null,
  status: 'ready',
  progress: 1,
  filename: 'conversoes.zip',
  size_bytes: 1024,
  kind: 'zip',
  included_count: 2,
  skipped: [],
  error_code: null,
  created_at: '2026-11-30T00:00:00.000Z',
  expires_at: null,
};

describe('BundleProgressToast', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    activeBundleIds.mockReturnValue(['bundle-1']);
    useBundles.mockReturnValue({ data: { items: [READY_BUNDLE] } });
    downloadBundle.mockResolvedValue(new Blob(['zip']));
  });

  it('espera clique explícito para baixar e mantém a ação disponível após a tentativa', async () => {
    render(<BundleProgressToast />);
    expect(screen.getByText('Pacote pronto')).toBeInTheDocument();
    const download = screen.getByRole('button', { name: 'Baixar' });
    expect(downloadBundle).not.toHaveBeenCalled();

    fireEvent.click(download);

    await waitFor(() => expect(downloadBundle).toHaveBeenCalledWith('bundle-1'));
    expect(downloadBlob).toHaveBeenCalledWith(expect.any(Blob), 'conversoes.zip');
    expect(untrackBundle).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Baixar' })).toBeInTheDocument();
  });
});
