import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import { FieldsPreview } from '@/components/fields-preview';

vi.mock('@/services/conversions', () => ({
  getFieldsPreview: vi.fn(),
}));

import { getFieldsPreview } from '@/services/conversions';

function renderPreview(props: Partial<Parameters<typeof FieldsPreview>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <FieldsPreview conversionId="conv-1" {...props} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.mocked(getFieldsPreview).mockResolvedValue({
    layout: 'wide',
    headers: ['Nome', 'CPF'],
    rows: [['José da Silva', '123.456.789-00']],
    total_rows: 1,
    total_fields: 2,
    offset: 0,
    limit: 200,
  });
});

describe('FieldsPreview (P2-T7)', () => {
  it('mostra a prévia com os cabeçalhos e a linha do exemplo', async () => {
    renderPreview();
    expect(await screen.findByText('José da Silva')).toBeInTheDocument();
    expect(screen.getByText('CPF')).toBeInTheDocument();
    expect(screen.getByText(/2 campo\(s\)/)).toBeInTheDocument();
  });

  it('avisa quando nenhum campo foi detectado', async () => {
    vi.mocked(getFieldsPreview).mockResolvedValue({
      layout: 'wide',
      headers: [],
      rows: [],
      total_rows: 0,
      total_fields: 0,
      offset: 0,
      limit: 200,
    });
    renderPreview();
    expect(await screen.findByText(/Nenhum campo/i)).toBeInTheDocument();
  });

  it('propaga erro com ação de retry', async () => {
    vi.mocked(getFieldsPreview).mockRejectedValue(new Error('boom'));
    renderPreview();
    expect(await screen.findByText(/boom/i, {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
