import { describe, expect, it, vi, afterEach } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Conversion } from '@pdf2x/contracts';

import { useCancelConversion, useConversion } from '@/hooks/use-conversions';
import { queryKeys } from '@/lib/query-keys';

const DETAIL: Conversion = {
  conversion_id: 'conv-9',
  status: 'cancelled',
  stage: 'failed',
  progress: 1,
  progress_indeterminate: false,
  quality: 'failed',
  document: {
    document_id: 'doc-9',
    filename: 'contrato.pdf',
    size_bytes: 1024,
    mime_type: 'application/pdf',
    created_at: '2026-01-01T00:00:00Z',
  },
  run: { run_id: 'run-9', attempt: 1, started_at: null, finished_at: null },
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:01Z',
  links: {},
} as unknown as Conversion;

function Probe({ onConversion }: { onConversion: (conversion: Conversion) => void }) {
  const cancel = useCancelConversion('conv-9');
  // The live page subscribes to the detail query; after cancellation the
  // invalidation refetches it and the UI must render the complete payload.
  const detail = useConversion('conv-9');
  return (
    <div>
      <button
        type="button"
        onClick={() =>
          cancel.mutate(undefined, {
            onSuccess: (conversion) => onConversion(conversion),
          })
        }
      >
        {cancel.isPending ? 'cancelando' : 'cancelar'}
      </button>
      <span data-testid="detail">
        {detail.data ? `${detail.data.status}:${detail.data.run?.run_id ?? 'sem-run'}` : 'carregando'}
      </span>
    </div>
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('useCancelConversion — P6-A4 (sem mock de formato da resposta)', () => {
  it('não quebra com a resposta real do backend e invalida o detalhe', async () => {
    // Real backend contract (P6-A4/BE-04): POST /cancel answers with the FULL
    // conversion detail. No partial body is fabricated here.
    let release!: (value: Response) => void;
    const pending = new Promise<Response>((resolve) => {
      release = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/cancel')) {
        return pending;
      }
      return new Response(JSON.stringify(DETAIL), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock as unknown as typeof fetch);

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    // A pre-existing detail that a live page would be rendering: it must be
    // replaced by the server payload, not by a partial cancel body.
    queryClient.setQueryData(queryKeys.conversions.detail('conv-9'), {
      ...DETAIL,
      status: 'processing',
    });

    let received: Conversion | null = null;
    render(
      <QueryClientProvider client={queryClient}>
        <Probe onConversion={(conversion) => (received = conversion)} />
      </QueryClientProvider>,
    );

    expect(screen.getByRole('button', { name: /cancelar/i }).textContent).toBe('cancelar');
    act(() => {
      screen.getByRole('button', { name: /cancelar/i }).click();
    });
    // react-query flushes the pending state asynchronously; the fetch promise
    // is held, so the window is observable through waitFor.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /cancelando/i })).toBeInTheDocument(),
    );

    await act(async () => {
      release(new Response(JSON.stringify(DETAIL), { status: 202 }));
    });
    await waitFor(() => expect(received).not.toBeNull());
    // Reading run.run_id on the refetched detail must be safe (UI-04): the
    // subscribed page renders the full server payload.
    await waitFor(() =>
      expect(screen.getByTestId('detail').textContent).toBe('cancelled:run-9'),
    );
  });
});
