import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ResultOverview } from '@pdf2x/contracts';

import type { ConversionArtifact } from '@/services/conversions';
import { ResultActions } from '@/components/result-actions';

vi.mock('@/services/conversions', () => ({
  listExports: vi.fn(),
  createExport: vi.fn(),
  downloadExcel: vi.fn(),
  downloadExport: vi.fn(),
}));

import { createExport, downloadExcel, downloadExport, listExports } from '@/services/conversions';

const OVERVIEW: ResultOverview = {
  conversion_id: 'conv-1',
  run_id: 'run-1',
  status: 'completed',
  quality: 'validated',
  publication_status: 'approved',
  counts: { pages: 2, tables: 1, sheets: 3, cells: 40, records: 2, fields: 4 },
  available_formats: ['xlsx', 'txt', 'csv'],
  default_sheet: 'Todos os dados',
  warning_counts: { total: 0, error: 0, critical: 0, warning: 0 },
  partial: false,
  pages_failed: 0,
  pages_total: 2,
  download_url: '/api/v1/conversions/conv-1/download',
  audit_url: '/api/v1/conversions/conv-1/audit',
};

function artifact(format: string, filename: string): ConversionArtifact {
  return {
    export_id: `exp_${format}`,
    format,
    filename,
    mime_type: 'text/plain',
    size_bytes: 12,
    sha256: 'a'.repeat(64),
    publication_status: 'approved',
    download_url: `/api/v1/conversions/conv-1/exports/exp_${format}/download`,
    warnings: [],
    options: {},
    manifest: {},
  } as unknown as ConversionArtifact;
}

function renderBar(
  overrides: Partial<ResultOverview> = {},
  exports: ConversionArtifact[] = [],
  exportsError: Error | null = null,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  if (exportsError) {
    vi.mocked(listExports).mockRejectedValue(exportsError);
  } else {
    vi.mocked(listExports).mockResolvedValue({ items: exports, total: exports.length });
  }
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <ResultActions
          conversionId="conv-1"
          overview={{ ...OVERVIEW, ...overrides }}
          filename="relatorio-janeiro.pdf"
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

async function openMenu() {
  const trigger = await screen.findByRole('button', { name: /baixar/i });
  // Radix DropdownMenuTrigger toggles on keydown in jsdom (no PointerEvent).
  fireEvent.keyDown(trigger, { key: 'Enter' });
}

beforeEach(() => {
  vi.mocked(downloadExcel).mockResolvedValue(new Blob(['PK']));
  vi.mocked(downloadExport).mockResolvedValue(new Blob(['x']));
  URL.createObjectURL = vi.fn(() => 'blob:test-download');
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
});

describe('ResultActions — barra única de downloads (P6-A2/D2)', () => {
  it('oferece Excel completo, Texto e Tabelas no menu', async () => {
    renderBar({}, [artifact('txt', 'relatorio-janeiro.txt'), artifact('csv', 'relatorio-janeiro.csv')]);
    await openMenu();
    expect(await screen.findByRole('menuitem', { name: /excel completo/i })).toBeEnabled();
    expect(screen.getByRole('menuitem', { name: /texto/i })).toBeEnabled();
    expect(screen.getByRole('menuitem', { name: /tabelas/i })).toBeEnabled();
    expect(downloadExcel).not.toHaveBeenCalled();
  });

  it('Excel indisponível aparece desabilitado com motivo', async () => {
    renderBar({ available_formats: ['txt'] }, [artifact('txt', 'relatorio-janeiro.txt')]);
    await openMenu();
    const item = await screen.findByRole('menuitem', { name: /excel completo/i });
    expect(item).toHaveAttribute('data-disabled');
    expect(item.textContent).toMatch(/indispon/i);
  });

  it('CSV sem tabelas aparece desabilitado com motivo', async () => {
    renderBar({ counts: { pages: 1, tables: 0, sheets: 1, cells: 5, records: 0, fields: 0 } }, [
      artifact('txt', 'relatorio-janeiro.txt'),
    ]);
    await openMenu();
    const item = await screen.findByRole('menuitem', { name: /tabelas/i });
    expect(item).toHaveAttribute('data-disabled');
    expect(item.textContent).toMatch(/sem tabelas/i);
  });

  it('formato ausente com possibilidade de geração dispara POST /exports', async () => {
    vi.mocked(createExport).mockResolvedValue(artifact('csv', 'relatorio-janeiro.csv'));
    renderBar({}, [artifact('txt', 'relatorio-janeiro.txt')]);
    await openMenu();
    fireEvent.click(await screen.findByRole('menuitem', { name: /gerar agora/i }));
    await waitFor(() => expect(createExport).toHaveBeenCalledWith('conv-1', 'csv', expect.anything()));
  });

  it('gera e baixa CSV de campos no primeiro clique, depois baixa o artefato sem regenerar', async () => {
    const fieldsCsv = artifact('fields_csv', 'relatorio-janeiro-fields.csv');
    vi.mocked(createExport).mockResolvedValue(fieldsCsv);
    vi.mocked(listExports)
      .mockResolvedValueOnce({ items: [], total: 0 })
      .mockResolvedValue({ items: [fieldsCsv], total: 1 });
    renderBar();

    await openMenu();
    fireEvent.click(await screen.findByRole('menuitem', { name: /campos \(\.csv\)/i }));
    await waitFor(() => expect(createExport).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(downloadExport).toHaveBeenCalledWith('conv-1', 'exp_fields_csv'));

    await openMenu();
    fireEvent.click(await screen.findByRole('menuitem', { name: /campos \(\.csv\)/i }));
    await waitFor(() => expect(downloadExport).toHaveBeenCalledTimes(2));
    expect(createExport).toHaveBeenCalledTimes(1);
  });

  it('erro da listagem de exports é visível e permite tentar de novo (UI-15)', async () => {
    renderBar({}, [], new Error('boom'));
    expect(
      await screen.findByText(/não foi possível carregar os arquivos/i, {}, { timeout: 6000 }),
    ).toBeInTheDocument();
    const retry = screen.getByRole('button', { name: /tentar de novo/i });
    vi.mocked(listExports).mockResolvedValue({ items: [], total: 0 });
    fireEvent.click(retry);
    // 1 inicial + 2 retries do hook + 1 clique manual.
    await waitFor(() => expect(listExports).toHaveBeenCalledTimes(4));
  });

  it('download usa o nome do documento (UI-14)', async () => {
    renderBar({}, [artifact('txt', 'relatorio-janeiro.txt')]);
    await openMenu();
    fireEvent.click(await screen.findByRole('menuitem', { name: /texto/i }));
    await waitFor(() =>
      expect(downloadExport).toHaveBeenCalledWith('conv-1', 'exp_txt'),
    );
  });

  it('quarentena desabilita os downloads', () => {
    renderBar({ publication_status: 'quarantined' });
    expect(screen.getByRole('button', { name: /downloads indispon/i })).toBeDisabled();
  });
});
