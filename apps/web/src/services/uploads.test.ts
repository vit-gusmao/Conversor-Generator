import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAuthSessionRecovery, setAuthTokenGetter } from '@/lib/api';
import { putPart } from '@/services/uploads';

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

describe('putPart', () => {
  it('retries only the part rejected by an expired session', async () => {
    setAuthSessionRecovery(async () => 'renewed-token');
    fetchMock.mockImplementation(async (url, init) => {
      const part = String(url).split('/').at(-1);
      const authorization = new Headers(init?.headers).get('Authorization');
      if (part === '1' && authorization === 'Bearer expired-token') {
        return new Response(
          JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({ accepted: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    await putPart('upload-1', 0, new Blob(['first']), 'a'.repeat(64));
    await putPart('upload-1', 1, new Blob(['second']), 'b'.repeat(64));

    const paths = fetchMock.mock.calls.map(([url]) => String(url));
    expect(paths.filter((path) => path.endsWith('/parts/0'))).toHaveLength(1);
    expect(paths.filter((path) => path.endsWith('/parts/1'))).toHaveLength(2);
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get('Authorization')).toBe('Bearer renewed-token');
  });
});
