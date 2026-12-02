import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, buildUrl, fetchWithAuthRecovery, setAuthSessionRecovery, setAuthTokenGetter } from '@/lib/api';

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockReset();
  setAuthTokenGetter(() => null);
  setAuthSessionRecovery(null);
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('apiFetch', () => {
  it('renews an anonymous session and retries once after UNAUTHENTICATED', async () => {
    setAuthTokenGetter(() => 'expired-token');
    setAuthSessionRecovery(async () => {
      setAuthTokenGetter(() => 'renewed-token');
      return 'renewed-token';
    });
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          error: { code: 'UNAUTHENTICATED', message: 'Token inválido ou expirado.', details: {} },
        }, 401),
      )
      .mockResolvedValueOnce(jsonResponse({ items: [] }));

    await expect(apiFetch('/conversions')).resolves.toEqual({ items: [] });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('Authorization')).toBe('Bearer expired-token');
    expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get('Authorization')).toBe('Bearer renewed-token');
  });

  it('does not renew a session after FORBIDDEN', async () => {
    const renew = vi.fn(async () => 'renewed-token');
    setAuthSessionRecovery(renew);
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'FORBIDDEN', message: 'Forbidden', details: {} } }, 403),
    );

    await expect(apiFetch('/conversions')).rejects.toMatchObject({ code: 'FORBIDDEN', status: 403 });

    expect(renew).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does not renew a session when the request has a network failure', async () => {
    const renew = vi.fn(async () => 'renewed-token');
    setAuthSessionRecovery(renew);
    fetchMock.mockRejectedValue(new TypeError('offline'));

    await expect(apiFetch('/conversions')).rejects.toMatchObject({ code: 'NETWORK_ERROR' });

    expect(renew).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('shares one session renewal across concurrent unauthenticated requests', async () => {
    let finishRenewal!: (token: string) => void;
    const renew = vi.fn(() => new Promise<string>((resolve) => { finishRenewal = resolve; }));
    setAuthSessionRecovery(renew);
    fetchMock.mockImplementation(async (url, init) => {
      const authorization = new Headers(init?.headers).get('Authorization');
      if (authorization === 'Bearer renewed-token') return jsonResponse({ url });
      return jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401);
    });

    const first = apiFetch<{ url: string }>('/conversions/first');
    const second = apiFetch<{ url: string }>('/conversions/second');
    await vi.waitFor(() => expect(renew).toHaveBeenCalledTimes(1));
    finishRenewal('renewed-token');

    await expect(Promise.all([first, second])).resolves.toHaveLength(2);
    expect(renew).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('reuses the renewed token when a late 401 arrives from the previous token', async () => {
    setAuthTokenGetter(() => 'expired-token');
    const renew = vi.fn(async () => {
      setAuthTokenGetter(() => 'renewed-token');
      return 'renewed-token';
    });
    setAuthSessionRecovery(renew);
    let releaseLateResponse!: (response: Response) => void;
    fetchMock.mockImplementation((url, init) => {
      const authorization = new Headers(init?.headers).get('Authorization');
      if (authorization === 'Bearer renewed-token') return Promise.resolve(jsonResponse({ ok: true }));
      if (String(url).endsWith('/late')) {
        return new Promise<Response>((resolve) => { releaseLateResponse = resolve; });
      }
      return Promise.resolve(
        jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401),
      );
    });

    const late = fetchWithAuthRecovery('/api/v1/late', {
      headers: { Authorization: 'Bearer expired-token' },
    });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const first = fetchWithAuthRecovery('/api/v1/first', {
      headers: { Authorization: 'Bearer expired-token' },
    });
    await expect(first).resolves.toMatchObject({ status: 200 });
    releaseLateResponse(
      jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401),
    );

    await expect(late).resolves.toMatchObject({ status: 200 });
    expect(renew).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it('does not replay a request with a non-replayable stream body', async () => {
    const renew = vi.fn(async () => 'renewed-token');
    setAuthSessionRecovery(renew);
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401),
    );
    const body = new ReadableStream<Uint8Array>({ start(controller) { controller.enqueue(new Uint8Array([1])); } });

    const response = await fetchWithAuthRecovery('/api/v1/stream', { method: 'POST', body });

    expect(response.status).toBe(401);
    expect(renew).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('keeps an aborted request aborted while session renewal is in flight', async () => {
    let finishRenewal!: (token: string) => void;
    setAuthSessionRecovery(() => new Promise<string>((resolve) => { finishRenewal = resolve; }));
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401),
    );
    const controller = new AbortController();

    const pending = fetchWithAuthRecovery('/api/v1/conversions', { signal: controller.signal });
    await vi.waitFor(() => expect(finishRenewal).toBeDefined());
    controller.abort();
    finishRenewal('renewed-token');

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('rejects immediately when aborted while the shared renewal never resolves', async () => {
    let finishRenewal!: () => void;
    const renew = vi.fn(() => new Promise<string>((resolve) => { finishRenewal = () => resolve('renewed-token'); }));
    setAuthSessionRecovery(renew);
    fetchMock.mockImplementation(async (_url, init) =>
      new Headers(init?.headers).get('Authorization') === 'Bearer renewed-token'
        ? jsonResponse({ ok: true })
        : jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {} } }, 401),
    );
    const controller = new AbortController();

    const pending = fetchWithAuthRecovery('/api/v1/conversions/cancelled', { signal: controller.signal });
    const shared = fetchWithAuthRecovery('/api/v1/conversions/active', {});
    await vi.waitFor(() => expect(finishRenewal).toBeDefined());
    controller.abort();

    const outcome = await Promise.race([
      pending.then(() => 'resolved', (cause: unknown) =>
        cause instanceof DOMException && cause.name === 'AbortError' ? 'aborted' : 'other',
      ),
      new Promise<string>((resolve) => setTimeout(() => resolve('still waiting'), 100)),
    ]);
    finishRenewal();
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    await expect(shared).resolves.toMatchObject({ status: 200 });
    expect(outcome).toBe('aborted');
    expect(renew).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('does not recursively retry an unauthenticated bootstrap request', async () => {
    const renew = vi.fn(async () => 'renewed-token');
    setAuthSessionRecovery(renew);
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'required', details: {} } }, 401),
    );

    await expect(apiFetch('/auth/anonymous', { method: 'POST' })).rejects.toMatchObject({
      code: 'UNAUTHENTICATED',
      status: 401,
    });

    expect(renew).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('passes the abort signal to fetch', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));
    const controller = new AbortController();

    await apiFetch('/batches/b1/items', { method: 'POST', json: {}, signal: controller.signal });

    const [, init] = fetchMock.mock.calls[0]!;
    expect(init?.signal).toBe(controller.signal);
  });

  it('rethrows an aborted request as the AbortError, not as an ApiError', async () => {
    fetchMock.mockImplementation(
      (_url, init) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          );
        }),
    );
    const controller = new AbortController();

    const pending = apiFetch('/conversions', { signal: controller.signal }).catch(
      (cause: unknown) => cause,
    );
    controller.abort();
    const error = await pending;

    expect(error).toBeInstanceOf(DOMException);
    expect((error as DOMException).name).toBe('AbortError');
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it('parses the documented error envelope into ApiError', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: { code: 'FILE_TOO_LARGE', message: 'Arquivo grande', details: { max: 10 } } }, 400),
    );

    const error = await apiFetch('/conversions').catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      code: 'FILE_TOO_LARGE',
      message: 'Arquivo grande',
      details: { max: 10 },
      status: 400,
    });
  });

  it('falls back to the raw body when the error is not JSON', async () => {
    fetchMock.mockResolvedValue(new Response('upstream boom', { status: 500 }));

    const error = await apiFetch('/health').catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: 'HTTP_500', message: 'upstream boom', status: 500 });
  });

  it('injects the bearer token, the device id and JSON headers', async () => {
    window.localStorage.setItem('pdf2x.device_id', 'device-123');
    setAuthTokenGetter(() => 'token-abc');
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await apiFetch('/conversions', { method: 'POST', json: { hello: 'world' } });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('/api/v1/conversions');
    const headers = new Headers(init?.headers);
    expect(headers.get('Authorization')).toBe('Bearer token-abc');
    expect(headers.get('x-device-id')).toBe('device-123');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(init?.body).toBe(JSON.stringify({ hello: 'world' }));
  });

  it('does not send Authorization when there is no token', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    await apiFetch('/settings');

    const headers = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(headers.has('Authorization')).toBe(false);
    expect(headers.get('x-device-id')).toBeTruthy();
  });

  it('builds query strings and skips empty values', () => {
    expect(buildUrl('/conversions', { page: 2, q: 'nota fiscal', empty: undefined, nil: null })).toBe(
      '/api/v1/conversions?page=2&q=nota+fiscal',
    );
    expect(buildUrl('conversions')).toBe('/api/v1/conversions');
  });

  it('returns undefined for empty successful responses', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(apiFetch('/conversions/1')).resolves.toBeUndefined();
  });
});
