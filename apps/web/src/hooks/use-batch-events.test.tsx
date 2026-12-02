import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { setAuthSessionRecovery, setAuthTokenGetter } from '@/lib/api';
import { useBatchEvents } from '@/hooks/use-batch-events';

function openResponse(): Response {
  const body = new ReadableStream<Uint8Array>({ start() { /* keep the connection open */ } });
  return { ok: true, status: 200, headers: new Headers(), body } as unknown as Response;
}

describe('useBatchEvents', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    fetchMock.mockReset();
    setAuthTokenGetter(() => 'expired-token');
    setAuthSessionRecovery(null);
  });

  afterEach(() => {
    setAuthTokenGetter(() => null);
    setAuthSessionRecovery(null);
    vi.unstubAllGlobals();
  });

  it('renews the session and retries the batch event stream after UNAUTHENTICATED', async () => {
    setAuthSessionRecovery(async () => {
      setAuthTokenGetter(() => 'renewed-token');
      return 'renewed-token';
    });
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    fetchMock.mockResolvedValue(openResponse());

    const { result, unmount } = renderHook(() => useBatchEvents('batch-1'));

    await waitFor(() => expect(result.current.connection).toBe('open'));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('Authorization')).toBe('Bearer expired-token');
    expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get('Authorization')).toBe('Bearer renewed-token');
    unmount();
  });
});
