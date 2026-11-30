import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AutomationWizardPage } from '@/pages/automation-wizard-page';

const mocks = vi.hoisted(() => ({
  createSource: vi.fn(),
  validateSource: vi.fn(),
  createSchedule: vi.fn(),
}));

vi.mock('@/hooks/use-sources', () => ({
  useSourceRoots: () => ({
    data: [{ id: 'root-1', access: 'read', runtime_available: true, label: 'Documentos' }],
    refetch: vi.fn(),
  }),
  useCreateSource: () => ({ mutateAsync: mocks.createSource, isPending: false }),
  useValidateSource: () => ({ mutateAsync: mocks.validateSource, isPending: false }),
}));

vi.mock('@/hooks/use-schedules', () => ({
  useCreateSchedule: () => ({ mutateAsync: mocks.createSchedule, isPending: false }),
}));

vi.mock('@/lib/platform', () => ({
  isDesktopRuntime: () => false,
  pickSource: vi.fn(),
}));

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AutomationWizardPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AutomationWizardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.createSource.mockResolvedValue({ id: 'source-1' });
    mocks.validateSource.mockResolvedValue({ ok: true, total_files: 3, estimated_files: 3, total_bytes: 300 });
    mocks.createSchedule.mockResolvedValue({ id: 'schedule-1' });
  });

  it('requires an explicit opt-in for a consolidated workbook', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.selectOptions(screen.getByLabelText(/Raiz autorizada/i), 'root-1');
    await user.type(screen.getByPlaceholderText('Documentos financeiros'), 'Financeiro');
    await user.click(screen.getByRole('button', { name: 'Próximo' }));
    await user.click(await screen.findByRole('button', { name: 'Próximo' }));

    const consolidate = screen.getByRole('checkbox', { name: /gerar um único excel/i });
    expect(consolidate).not.toBeChecked();

    await user.click(screen.getByLabelText(/Excel completo/i));
    expect(consolidate).not.toBeChecked();
    await user.click(consolidate);
    await user.click(screen.getByRole('button', { name: 'Próximo' }));
    await user.click(screen.getByRole('button', { name: 'Criar automação' }));

    await waitFor(() => expect(mocks.createSchedule).toHaveBeenCalled());
    const payload = mocks.createSchedule.mock.calls[0][0];
    expect(payload.outputs.consolidated).toMatchObject({ enabled: true, format: 'xlsx' });
    expect(payload.outputs.formats).toContain('xlsx');
  });
});
