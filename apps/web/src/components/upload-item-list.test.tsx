import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { defaultConversionOptions } from '@pdf2x/contracts';
import { UploadItemList } from '@/components/upload-item-list';
import type { UploadItem } from '@/stores/upload-queue';

const item: UploadItem = {
  clientItemId: 'item-1',
  filename: 'relatorio.pdf',
  size: 20,
  kind: 'pdf',
  options: defaultConversionOptions('pdf'),
  state: 'needs_reselection',
};

describe('UploadItemList', () => {
  it('offers a file picker for a persisted item that needs reselection', () => {
    const onReselect = vi.fn();
    render(<UploadItemList items={[item]} onReselect={onReselect} />);
    const input = screen.getByLabelText(/selecionar relatorio.pdf novamente/i) as HTMLInputElement;
    const file = new File(['%PDF-1.4'], 'relatorio.pdf', { type: 'application/pdf' });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onReselect).toHaveBeenCalledWith('item-1', file);
  });

  it('disables removals while a batch submission is active', () => {
    render(<UploadItemList items={[{ ...item, state: 'queued' }]} onRemove={vi.fn()} busy />);
    expect(screen.getByRole('button', { name: /remover relatorio.pdf/i })).toBeDisabled();
  });
});
